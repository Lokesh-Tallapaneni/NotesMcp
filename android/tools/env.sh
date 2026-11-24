# Source me from Git Bash:  source tools/env.sh
# Pins the toolchain for this project. Every value can be overridden by exporting it first.
# Windows paths use forward slashes so both bash and the JVM accept them.

export JAVA_HOME="${NOTESMCP_JAVA_HOME:-C:/Program Files/Android/Android Studio/jbr}"   # JBR 17; system JDK 25 is too new for AGP
export ANDROID_HOME="${ANDROID_HOME:-${LOCALAPPDATA:-$HOME/AppData/Local}/Android/Sdk}"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export GRADLE_USER_HOME="${GRADLE_USER_HOME:-D:/dev/gradle-home}"                        # keep caches off the full C: drive

_nm_unix() { if command -v cygpath >/dev/null 2>&1; then cygpath -u "$1"; else printf '%s' "$1"; fi; }
export PATH="$(_nm_unix "$JAVA_HOME")/bin:$(_nm_unix "$ANDROID_HOME")/platform-tools:$PATH"
unset -f _nm_unix

if [ ! -x "$(command -v java)" ] || [ ! -d "$JAVA_HOME" ]; then
  echo "env.sh: JAVA_HOME not found: $JAVA_HOME" >&2
fi
if ! command -v adb >/dev/null 2>&1; then
  echo "env.sh: adb not found under $ANDROID_HOME/platform-tools" >&2
fi
