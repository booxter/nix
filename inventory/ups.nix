{
  # These guests cannot reach NUT. Proxmox stops them during host shutdown.
  shutdownWithHost = [ "zoltar" ];

  clients = {
    builder1 = "prx1-lab";
    builder2 = "prx1-lab";
    builder3 = "prx1-lab";
    ci = "prx1-lab";
    fana = "prx1-lab";
    gw = "prx1-lab";
    mmini = "frame";
    nv = "nvws";
    org = "prx1-lab";
    pki = "prx1-lab";
    prx2-lab = "prx1-lab";
    prx3-lab = "prx1-lab";
    srvarr = "prx1-lab";
  };

  servers = {
    beast.deviceName = "BEAST-UPS";
    frame.deviceName = "FRAME-UPS";
    nvws.deviceName = "NVWS-UPS";
    prx1-lab.deviceName = "PRX1-LAB-UPS";
  };
}
