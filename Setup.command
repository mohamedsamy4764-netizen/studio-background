#!/bin/bash
# First-time setup on a new Mac (and a fallback launcher).
# After this, open «Studio Background.app».
cd "$(dirname "$0")" || exit 1
clear
echo "Studio Background"
echo "================="

VENV="$HOME/Library/Application Support/Studio Background/venv"
mkdir -p "$(dirname "$VENV")"
if [ ! -x "$VENV/bin/python" ] || ! "$VENV/bin/python" -c "import rembg, scipy, cv2" 2>/dev/null; then
  echo "بنجهّز البرنامج. دي مرة واحدة بس، ومحتاجة نت، وممكن تاخد كام دقيقة."
  echo

  UV="$(command -v uv || true)"
  [ -z "$UV" ] && [ -x "$HOME/.local/bin/uv" ] && UV="$HOME/.local/bin/uv"
  if [ -z "$UV" ]; then
    echo "١/٢  بننزّل أداة التجهيز (uv)..."
    if ! curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null; then
      echo "ما قدرناش ننزّل أداة التجهيز. اتأكد إن النت شغال وافتح الملف ده تاني."
      { [ -t 0 ] && read -r -p "دوس Enter للخروج"; }; exit 1
    fi
    UV="$HOME/.local/bin/uv"
  fi

  echo "٢/٢  بننزّل Python والمكتبات..."
  rm -rf "$VENV"
  if ! "$UV" venv -q --python 3.12 "$VENV" || ! "$UV" pip install -q --python "$VENV/bin/python" -r requirements.txt; then
    echo "التجهيز فشل. اتأكد إن النت شغال وافتح الملف ده تاني."
    { [ -t 0 ] && read -r -p "دوس Enter للخروج"; }; exit 1
  fi
  echo
  echo "خلص التجهيز."
  echo "من هنا ورايح افتح «Studio Background.app» اللي في نفس الفولدر."
  echo "أول مرة تقص فيها صور، البرنامج هينزّل موديل القص (حوالي ١ جيجا)."
  echo
fi

[ -n "$STUDIO_SETUP_ONLY" ] && exit 0
echo "البرنامج شغال. سيب الشباك ده مفتوح، واقفله لما تخلص."
exec "$VENV/bin/python" app/server.py
