{
  changelog = "https://github.com/madeofpendletonwool/PinePods/releases/tag/{tag}";
  digest = "sha256:42f242580b563e262314faa2da9ac271cb10a33de8b8f79b83784cc61e903b7a";
  hash = "sha256-C3fu2T5fb9wkc+CfXtB88gqaTF5TFlv4bao0uzuPTI0=";
  image = "docker.io/madeofpendletonwool/pinepods";
  openapi = {
    hash = "sha256-+08jr9nwsA/HRp3jxMWbVnDDeE+9YQehiXXNBMqXgxw=";
    url = "https://raw.githubusercontent.com/madeofpendletonwool/PinePods/{tag}/rust-api/openapi.json";
  };
  tag = "0.9.3";
  tagRegex = "^[0-9]+\\.[0-9]+\\.[0-9]+$";
}
