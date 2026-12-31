import getpass
import ipaddress
import socket
import subprocess
import concurrent.futures
import paramiko
import re
import sys


MAX_WORKERS = 64
SSH_PORT = 22
SSH_TIMEOUT = 2


def get_local_networks():
    """Detect real LAN networks and exclude virtual interfaces."""

    result = subprocess.check_output(
        ["ip", "-o", "-f", "inet", "addr", "show"],
        text=True
    )

    excluded = (
        "lo", "docker", "br-", "veth",
        "virbr", "tun", "tap", "tailscale",
        "wg", "podman"
    )

    networks = []

    for line in result.splitlines():

        parts = line.split()

        if len(parts) < 4:
            continue

        interface = parts[1]

        if any(interface.startswith(x) for x in excluded):
            continue

        match = re.search(
            r"inet (\d+\.\d+\.\d+\.\d+/\d+)",
            line
        )

        if not match:
            continue

        interface_ip = ipaddress.ip_interface(match.group(1))
        network = interface_ip.network

        if network.num_addresses <= 2:
            continue

        if network not in networks:
            networks.append(network)

    if not networks:
        raise RuntimeError("No local IPv4 networks found.")

    return networks


def get_local_ips():
    """Get local IPv4 addresses to avoid scanning ourselves."""

    result = subprocess.check_output(
        ["ip", "-o", "-f", "inet", "addr", "show"],
        text=True
    )

    ips = set()

    for match in re.finditer(
        r"inet (\d+\.\d+\.\d+\.\d+)/",
        result
    ):
        ips.add(match.group(1))

    return ips


def check_ssh(ip):
    """Check whether SSH is available."""

    try:
        sock = socket.create_connection(
            (str(ip), SSH_PORT),
            timeout=SSH_TIMEOUT
        )

        sock.close()
        return True

    except (socket.timeout, OSError):
        return False


def identify_jetson(ip, username, password):
    """Connect through SSH and identify NVIDIA Jetson hardware."""

    client = paramiko.SSHClient()

    # For trusted local networks.
    client.set_missing_host_key_policy(
        paramiko.AutoAddPolicy()
    )

    try:

        client.connect(
            hostname=str(ip),
            port=SSH_PORT,
            username=username,
            password=password or None,
            timeout=SSH_TIMEOUT,
            banner_timeout=SSH_TIMEOUT,
            auth_timeout=SSH_TIMEOUT,
            look_for_keys=True,
            allow_agent=True
        )

        command = r"""
        echo "HOSTNAME=$(hostname)"

        echo "IP=$(hostname -I)"

        echo "MODEL=$(tr -d '\000' < /proc/device-tree/model 2>/dev/null)"

        echo "TEGRA=$(cat /etc/nv_tegra_release 2>/dev/null)"

        echo "ARCH=$(uname -m)"

        echo "OS=$(grep PRETTY_NAME /etc/os-release 2>/dev/null)"
        """

        stdin, stdout, stderr = client.exec_command(
            command,
            timeout=5
        )

        output = stdout.read().decode(
            errors="replace"
        )

        client.close()

        # NVIDIA Jetson identification.
        output_lower = output.lower()

        is_jetson = (
            "nvidia" in output_lower
            and (
                "tegra" in output_lower
                or "jetson" in output_lower
            )
        ) or "tegra" in output_lower

        if is_jetson:

            return {
                "ip": str(ip),
                "details": output.strip()
            }

    except paramiko.AuthenticationException:
        return {
            "ip": str(ip),
            "error": "SSH authentication failed"
        }

    except Exception:
        pass

    finally:
        client.close()

    return None


def scan_network(networks, username, password):

    local_ips = get_local_ips()

    addresses = set()

    for network in networks:

        print(f"Preparing scan: {network}")

        # Prevent accidentally scanning enormous networks.
        if network.num_addresses > 4096:
            print(
                f"Skipping {network}: too large for automatic scanning."
            )
            continue

        for ip in network.hosts():

            if str(ip) not in local_ips:
                addresses.add(ip)

    print(f"\nTotal IP addresses to scan: {len(addresses)}")

    ssh_hosts = []

    print("\n[1/2] Checking SSH availability...\n")

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futures = {
            executor.submit(check_ssh, ip): ip
            for ip in addresses
        }

        for future in concurrent.futures.as_completed(futures):

            ip = futures[future]

            try:
                if future.result():
                    ssh_hosts.append(ip)
                    print(f"[SSH OPEN] {ip}")

            except Exception:
                pass

    print(f"\nSSH devices discovered: {len(ssh_hosts)}")

    print("\n[2/2] Identifying NVIDIA Jetson boards...\n")

    jetsons = []
    authentication_failures = []

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futures = {
            executor.submit(
                identify_jetson,
                ip,
                username,
                password
            ): ip
            for ip in ssh_hosts
        }

        for future in concurrent.futures.as_completed(futures):

            try:
                result = future.result()

                if not result:
                    continue

                if "error" in result:

                    authentication_failures.append(result["ip"])

                    print(
                        f"[AUTH FAILED] {result['ip']}"
                    )

                    continue

                jetsons.append(result)

                print("\n" + "=" * 55)
                print("NVIDIA JETSON FOUND!")
                print("=" * 55)

                print("IP ADDRESS:", result["ip"])
                print("INFORMATION:")
                print(result["details"])

                print("\nSSH COMMAND:")
                print(
                    f"ssh {username}@{result['ip']}"
                )

            except Exception:
                pass

    return jetsons, authentication_failures


def main():

    print("\n")
    print("=" * 55)
    print("       NVIDIA JETSON NETWORK DISCOVERY")
    print("=" * 55)

    username = input(
        "\nSSH username (leave empty for SSH keys): "
    ).strip()

    password = ""

    if username:
        password = getpass.getpass(
            "SSH password: "
        )

    try:
        networks = get_local_networks()

        print("\nDetected networks:")

        for network in networks:
            print(" ", network)

        jetsons, auth_failures = scan_network(
            networks,
            username,
            password
        )

        print("\n")
        print("=" * 55)
        print("             SCAN SUMMARY")
        print("=" * 55)

        print("Jetson boards found:", len(jetsons))

        for index, jetson in enumerate(jetsons, 1):

            print(
                f"{index}. {jetson['ip']}"
            )

        if auth_failures:

            print(
                "\nSSH authentication failed on:"
            )

            for ip in auth_failures:
                print(" ", ip)

            print(
                "\nCheck usernames, passwords, or SSH keys."
            )

        if not jetsons:

            print("\nNo Jetson boards identified.")

            print(
                "Check that the boards are powered on, "
                "connected to the same LAN, and running SSH."
            )

    except KeyboardInterrupt:

        print("\nScan interrupted.")

    except Exception as error:

        print("\nERROR:", error)


if __name__ == "__main__":
    main()