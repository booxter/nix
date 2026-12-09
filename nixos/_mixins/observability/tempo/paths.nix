let
  directory = "/run/alloy-otlp";
  socket = "${directory}/otlp.sock";
in
{
  inherit directory socket;
  endpoint = "unix://${socket}";
  httpEndpoint = "127.0.0.1:4318";
}
