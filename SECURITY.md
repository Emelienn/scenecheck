# Security and privacy

SceneCheck runs local FFmpeg/ffprobe and reads media listed in a user-supplied manifest. It does not expose a listening server, perform network calls, or request credentials. The extension allowlist and FFmpeg protocol whitelist reject ordinary URL/playlist access. Do not use manifests or malformed media from untrusted sources: decoder vulnerabilities are possible, and media formats can include unusual references.

Keep FFmpeg current. Review manifests before running, use a restricted local account if needed, and avoid enabling `--allow-external` for untrusted projects. The program resolves paths and normally rejects escape from the manifest directory, including symlinks.

Reports include local relative filenames, labels and still thumbnails. Treat them as potentially sensitive; only share them deliberately. The generator escapes report text and uses a restrictive CSP, but the report itself should not be opened from an untrusted source.

Security issues may be reported privately through the maintainer's available repository security-reporting mechanism. Include a small, synthetic reproduction and avoid sensitive files.

Revision comparisons read two JSON reports only, not the image asset links or original footage. The resulting comparison can still contain previously generated finding messages and declared labels. FrameRelay import validates local visual path boundaries, refuses remote and escaping paths, does not run FrameRelay or open its audio/caption files, and writes a new manifest alongside the original.
