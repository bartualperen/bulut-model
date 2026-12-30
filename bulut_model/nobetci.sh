#!/bin/bash
# Kiralik makinenin icinde calisir. Bilgisayar kapansa da sure dolunca makineyi siler.
D=@D@
U="@API@/api/v0/instances/$CONTAINER_ID/"
simdi() { date +%s; }
yaz() { echo "$1" >"$D/durum.t" && mv "$D/durum.t" "$D/durum"; }
istek() { curl -sS -m 30 -H "Authorization: Bearer $CONTAINER_API_KEY" -H 'Content-Type: application/json' "$@" "$U"; }
an() { # dosyadaki zaman; yoksa ya da bozuksa simdiden itibaren $2 saniye
  local v
  v=$(cat "$D/$1" 2>/dev/null)
  case $v in '' | *[!0-9]*) v=$(($(simdi) + $2)) && echo "$v" >"$D/$1" ;; esac
  echo "$v"
}
sil() {
  local n=0
  yaz "siliniyor $1"
  while :; do
    istek -X DELETE -d '{}'
    n=$((n + 1))
    [ $n -ge 6 ] && istek -X PUT -d '{"state":"stopped"}'
    sleep @ARA@
  done
}
BITIS=$(an bitis @SURE@)
KURULUM=$(an kurulum @KURULUM@)
until command -v curl >/dev/null; do
  yaz "bekle curl"
  apt-get update -qq && apt-get install -y -qq curl ca-certificates
  sleep 3
done
yetki() { istek -X PUT -d '{"state":"running"}' | grep -Eq '"success": *true'; }
for _ in 1 2 3 4 5 6; do
  yetki && T=1 && break
  sleep @ARA@
done
if [ "$T" ]; then yaz tamam; else yaz "hata yetki"; fi
SON=$(simdi)
ONCE=-1
while :; do
  S=$(simdi)
  [ "$S" -ge "$BITIS" ] && sil sure
  if [ -e "$D/hazir" ]; then
    C=$(grep -cE 'POST +"/(api/(chat|generate|embed|embeddings)|v1/)' "$D/ollama.log")
    G=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits 2>/dev/null | sort -n | tail -1)
    if [ "$C" != "$ONCE" ] || [ "${G:-0}" -ge 10 ] 2>/dev/null ||
      find ~/.ollama/models/blobs -name '*partial*' -mmin -2 2>/dev/null | grep -q .; then
      SON=$S
      ONCE=$C
    fi
    [ $((S - SON)) -ge @BOSTA@ ] && sil bosta
  else
    SON=$S
    [ "$S" -ge "$KURULUM" ] && sil kurulum
  fi
  sleep @ARA@
done
