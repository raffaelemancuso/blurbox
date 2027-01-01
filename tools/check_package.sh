# Installs a blurbox package on a clean system and tries it: the command, the
# render, the window, the menu entry, the uninstall. Run as root in a container:
#
#   docker run --rm -v "$PWD:/blurbox:ro" debian:stable \
#     bash /blurbox/tools/check_package.sh /blurbox/dist/blurbox-<version>-linux-x64.deb
#
# A folder given as second argument gets a screenshot of the window.
set -euo pipefail
package=$1 shots=${2:-}
. /etc/os-release
echo "== $PRETTY_NAME: $(basename "$package")"
ok() { echo "ok: $*"; }

case $package in
  *.deb)
    export DEBIAN_FRONTEND=noninteractive
    install() { apt-get install -y -qq --no-install-recommends "$@" > /tmp/install.log 2>&1 || { tail -30 /tmp/install.log; exit 1; }; }
    remove() { apt-get remove -y -qq blurbox > /dev/null 2>&1; }
    apt-get update -qq
    tools="xvfb x11-utils desktop-file-utils shared-mime-info imagemagick procps" ;;
  *.rpm)
    install() { dnf install -y -q --setopt=install_weak_deps=False "$@" > /tmp/install.log 2>&1 || { tail -30 /tmp/install.log; exit 1; }; }
    remove() { dnf remove -y -q blurbox > /dev/null 2>&1; }
    tools="xorg-x11-server-Xvfb xprop xwininfo desktop-file-utils shared-mime-info ImageMagick procps-ng" ;;
esac

# First with nothing but the package and what it asks for
install "$package"
blurbox --help > /dev/null
ok "installed, and the command starts"
mkdir -p /tmp/try && cd /tmp/try
/opt/blurbox/_internal/ffmpeg/bin/ffmpeg -v error -f lavfi -i testsrc2=size=320x240:rate=30:duration=2 \
  -c:v libx264 -pix_fmt yuv420p video.mp4
cat > video.blurbox <<'JSON'
{"app": "blurbox", "version": 1, "video": "video.mp4", "crf": 18, "position": 0,
 "areas": [{"x": 40, "y": 40, "w": 100, "h": 80, "effect": "black"}]}
JSON
blurbox render video.blurbox -o covered.mp4 > render.log 2>&1 || { cat render.log; exit 1; }
luma=$(/opt/blurbox/_internal/ffmpeg/bin/ffmpeg -v error -ss 1 -i covered.mp4 -vf crop=80:60:50:50,scale=1:1,format=gray \
  -frames:v 1 -f rawvideo - | od -An -tu1 | tr -d ' ')
[ "$luma" -le 17 ] || { echo "the area is not black: $luma"; exit 1; }
ok "a render covers its area"

# Every library finds those it asks for, as the program starts them: checked
# before Xvfb brings its own. Without one, a part such as drag and drop can
# stop working and say nothing
missing=$(find /opt/blurbox/_internal -name "*.so*" -not -path "*/ffmpeg/*" -exec \
  env LD_LIBRARY_PATH=/opt/blurbox/_internal ldd {} + 2> /dev/null | grep "not found" | sort -u || true)
[ -z "$missing" ] || { echo "libraries missing:"; echo "$missing"; exit 1; }
ok "no library is missing"

# A window, as the desktop sees it
fc-list | grep -q . || { echo "no font"; exit 1; }
install $tools
desktop-file-validate /usr/share/applications/blurbox.desktop
update-mime-database /usr/share/mime
grep -q "x-blurbox:\*.blurbox" /usr/share/mime/globs
ok "the menu entry is valid, and .blurbox is a known type"
Xvfb :9 -screen 0 1400x1000x24 > /dev/null 2>&1 &
export DISPLAY=:9
sleep 2
command=$(sed -n 's/^Exec=\([^ ]*\).*/\1/p' /usr/share/applications/blurbox.desktop)
"$command" video.blurbox > window.log 2>&1 &
window=$!
for _ in $(seq 60); do
  sleep 0.5
  id=$(xwininfo -root -tree | sed -n 's/^ *\(0x[0-9a-f]*\) .*("blurbox" "Blurbox").*/\1/p' | head -1)
  [ -n "$id" ] && break
done
[ -n "$id" ] || { echo "no window of class Blurbox"; cat window.log; xwininfo -root -tree; exit 1; }
sleep 4
kill -0 $window || { echo "the window closed"; cat window.log; exit 1; }
if grep -i "error\|traceback" window.log; then cat window.log; exit 1; fi
[ -z "$shots" ] || import -window root "$shots/$ID.png"
kill $window
ok "the window opens, and the desktop knows it as blurbox's"

remove
[ ! -e /opt/blurbox ] && [ ! -e /usr/bin/blurbox ] && [ ! -e /usr/share/applications/blurbox.desktop ]
ok "removed, leaving nothing behind"
