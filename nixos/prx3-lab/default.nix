{
  system.stateVersion = "25.11";

  hardware.cpu.amd.updateMicrocode = true;

  host.realm = "home";
  host.disko.layout = "plain";
  host.hardware.storage.smart.enable = true;
  host.proxmox.node = { };
  host.network.interfaces.enp5s0f0np0 = { };
}
