#!/bin/bash
# Tüm testleri 20 parça hâlinde aynı anda çalıştırır. Kredi harcamaz, internete çıkmaz.
cd "$(dirname "$0")/.." || exit 1
g=$(mktemp -d)
trap 'rm -rf "$g"' EXIT
mapfile -t hepsi < <(python3 -m pytest -q --collect-only -p no:cacheprovider --ignore tests/test_uygulama.py tests | grep '::')
[ ${#hepsi[@]} -gt 0 ] || { echo "Test bulunamadı"; exit 1; }
pids=()
for ((i = 0; i < 20; i++)); do
  parca=()
  for ((n = i; n < ${#hepsi[@]}; n += 20)); do parca+=("${hepsi[n]}"); done
  python3 -m pytest -q -p no:cacheprovider --basetemp="$g/t$i" "${parca[@]}" >"$g/$i" 2>&1 &
  pids+=($!)
done
kod=0
for ((i = 0; i < 20; i++)); do
  wait "${pids[i]}" || { kod=1; cat "$g/$i"; }
  tail -1 "$g/$i"
done
echo "Toplam ${#hepsi[@]} test, sonuç: $([ $kod = 0 ] && echo BAŞARILI || echo HATALI)"
exit $kod
