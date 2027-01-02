# usage: say.sh <bytes per file> files...   (a step shows ten notices at most)
most=$1; shift
for f in "$@"; do
  [ -f "$f" ] || continue
  head -c "$most" "$f" | split -C 3800 - part.
  for part in part.*; do
    text=$(sed 's/%/%25/g' "$part" | awk '{printf "%s%%0A", $0}')
    echo "::notice title=$f $part::$text"
  done
  rm part.*
done
