{
  src,
  version,
  python3,
  makeWrapper,
  runCommand,
  sox,
}:
let
  # Ad detection uses the remote Ollama backend. Only local GGUF models need llama.cpp.
  python = python3.withPackages (ps: [
    ps.fastapi
    ps.faster-whisper
    ps.huggingface-hub
    ps.pydantic
    ps.requests
    ps.uvicorn
  ]);
in
runCommand "pinepods-ai-${version}"
  {
    nativeBuildInputs = [ makeWrapper ];
  }
  ''
    install -Dm644 ${src}/pinepods-ai/main.py "$out/lib/main.py"
    makeWrapper ${python}/bin/python "$out/bin/pinepods-ai" \
      --add-flags "-m uvicorn --app-dir $out/lib main:app"

    export HOME="$TMPDIR"
    ${sox}/bin/sox -n -r 8000 -c 1 sample.wav trim 0 1
    ${python}/bin/python -c 'from faster_whisper.audio import decode_audio; assert len(decode_audio("sample.wav")) == 16000'
  ''
