# Contributing

1. Reproduce the issue using synthetic or appropriately licensed media and a tiny manifest. Do not attach confidential footage.
2. State the expected/actual findings and include Python, FFmpeg and operating-system versions.
3. Add a regression test that invokes the real CLI or the affected pure function.
4. Run `python -m unittest discover -s tests -v` and the real synthetic `scenecheck demo`.
5. Document thresholds and limitations; do not describe perceptual descriptors as semantic or biometric recognition.

Use readable code, standard-library dependencies where practical, and predictable non-destructive outputs. Contributions are under the MIT license.
