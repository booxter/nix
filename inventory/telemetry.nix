{
  loki = {
    port = 10443;
    path = "/loki/api/v1/push";
  };
  tempo = {
    port = 11443;
    path = "/v1/traces";
    producers = [ "srvarr" ];
  };
  tunnel.port = 18443;
}
