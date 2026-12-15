{
  aurral,
  aurralPlugins,
  jq,
  nodejs,
  runCommand,
}:
runCommand "aurral-schema.json" { } ''
  set -o pipefail
  cd ${aurral.src}
  export APP_VERSION=${aurral.version}
  ${nodejs}/bin/node --experimental-strip-types --input-type=module -e '
    import { defaultData } from "./backend/config/constants.ts";
    import { createDefaultQualityProfile } from "./backend/services/qualityProfileModel.ts";
    import { QUALITY_TIERS } from "./lib/qualityTiers.ts";
    console.log(JSON.stringify({
      ...defaultData.settings,
      qualityProfile: createDefaultQualityProfile(),
      tiers: QUALITY_TIERS.map(tier => tier.id),
    }));
  ' | ${jq}/bin/jq -eS --slurpfile plugin ${aurralPlugins.lidarr.src}/lidarr/manifest.json \
    -f ${./schema.jq} > "$out"
''
