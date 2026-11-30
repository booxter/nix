{
  pkgs,
  album,
  port,
  singleTrack ? false,
  splitImage ? false,
  multiDisc ? false,
  archived ? false,
}:
let
  ffmpeg = "${pkgs.ffmpeg-headless}/bin/ffmpeg";
  firstTrack = if archived then "-c:a libvorbis ${album}/01.oga" else "${album}/01.flac";
in
{
  preStart = ''
    mkdir -p ${album}
  ''
  + (
    if singleTrack then
      ''
        ${ffmpeg} -v error -y -f lavfi -i sine=frequency=440:duration=1 "${album}/Complete performance.flac"
        cp ${./single-track.cue} "${album}/Album.cue"
      ''
    else if multiDisc then
      ''
        for disc in 1 2; do
          dir="${album}/disc $disc"
          mkdir -p "$dir"
          ${ffmpeg} -v error -y -f lavfi -i "sine=frequency=440:duration=$((disc+1))" "$dir/Album.flac"
          cp ${./disc-image.cue} "$dir/Album.cue"
        done
      ''
    else if splitImage then
      ''
        ${ffmpeg} -v error -y -f lavfi -i sine=frequency=440:duration=2 "${album}/Album.flac"
        cp ${./album-image.cue} "${album}/Album.cue"
      ''
    else
      ''
        ${ffmpeg} -v error -y -f lavfi -i sine=frequency=440:duration=1 ${firstTrack}
        ${ffmpeg} -v error -y -f lavfi -i sine=frequency=880:duration=1 \
          -metadata title="Second track" ${album}/02.flac
      ''
  );
  environment =
    pkgs.lib.optionalAttrs singleTrack { SINGLE_TRACK = "1"; }
    // pkgs.lib.optionalAttrs archived { ARCHIVED_DOWNLOAD = "1"; }
    // pkgs.lib.optionalAttrs multiDisc { MULTI_DISC = "1"; };
  serviceConfig = {
    RuntimeDirectory = "lidarr-fixture";
    ExecStart = "${pkgs.python3}/bin/python3 ${./lidarr.py} ${album} ${toString port}";
  };
}
