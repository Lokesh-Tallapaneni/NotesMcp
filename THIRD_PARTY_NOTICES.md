# Third-party notices

NotesMCP is under the [Apache License 2.0](LICENSE). This repository also includes the work of others, which stays under its own licence.

## Fonts

All under the SIL Open Font License 1.1. The licence texts are beside the web fonts in `src/notesmcp/web/static/fonts/`, in `documentation/assets/fonts/`, and for the Android app in `android/app/src/main/assets/licenses/`.

| Font | Copyright | Used in |
|---|---|---|
| [Fraunces](https://github.com/undercasetype/Fraunces) | 2020 The Fraunces Project Authors | Web, Android |
| [IBM Plex Mono](https://github.com/IBM/plex) | 2017 IBM Corp. | Web, Android |
| [Inter](https://github.com/rsms/inter) | 2016 The Inter Project Authors | Web, Android, documentation |
| [Inter Tight](https://github.com/rsms/inter-tight) | 2022 The Inter Project Authors | Web, Android |
| [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) | 2020 The JetBrains Mono Project Authors | Web, Android, documentation |

## Scripts and tools

| Work | Licence | Where |
|---|---|---|
| [Mermaid](https://github.com/mermaid-js/mermaid) 11.17.2 | MIT, [text](documentation/assets/vendor/LICENSE-mermaid.txt) | Documentation site |
| [Redoc](https://github.com/Redocly/redoc) 2.5.4 | MIT, [text](documentation/assets/vendor/LICENSE-redoc.txt), and [the licences of what it bundles](documentation/assets/vendor/redoc.standalone.js.LICENSE.txt) | Documentation site |
| [Gradle wrapper](https://github.com/gradle/gradle) | Apache License 2.0 | `android/gradle/wrapper/` |

## Dependencies

Python and Android packages are downloaded when you install or build NotesMCP, and each keeps its own licence. They are listed in `pyproject.toml` with `uv.lock`, and in `android/gradle/libs.versions.toml`. Two Python packages are under the LGPL 3.0: `psycopg` (the optional Postgres driver) and `pystray` (the desktop app's tray icon).
