# Workstation network

Keep a console open and evacuate one node at a time. Apply the normal
fleet generation, verify native DHCP, MAC, SSH and cluster quorum, then
check the addressless access bridge and its VLAN uplink. Test an untagged
guest before proceeding. Keep workstation guests disconnected until all
migration targets pass and gateway policy is verified. Both installer and
installed guest use the same virtual NIC.

If management fails, stop the rollout. From the console select the previous
generation in the boot menu and reboot. Confirm native connectivity and
quorum before returning workloads. Keep the isolated guest off that node.

Allow new IPv4 TCP connections from the native LAN to workstation SSH,
from the monitoring host to mTLS scrapes, and from the workstation to
that host's dedicated ingestion ports. Allow gateway DNS over TCP and
UDP, DHCP and public internet egress. Match the destination after address
translation so a public alias cannot bypass isolation. Allow established
replies. Deny other traffic, including VPN, gateway management, private
destinations, peer guests, unsolicited ingress and IPv6. The addresses and
ports live in [agent-policy.nix](../../../common/_lib/agent-policy.nix).
