
cd "$(dirname "$0")/.."                       # the project folder

OUT="pcap_wireshark/selftest_$(date +%Y%m%d_%H%M%S).pcap"

dumpcap -i any -F pcap -f "tcp portrange 5000-5002" -w "$OUT" -q &
DUMPCAP=$!
sleep 2                                       # give dumpcap time to start

python3 client_and_servers/client.py --self-test "$@"
RESULT=$?

sleep 1                                       # let the last packets arrive
kill $DUMPCAP
wait $DUMPCAP 2>/dev/null

echo
echo "Saved $OUT ($(stat -c %s "$OUT") bytes). Open it with:  wireshark $OUT"
exit $RESULT
