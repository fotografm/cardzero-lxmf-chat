#!/usr/bin/env python3
"""cardzero TX/RX test: announce an LXMF identity 'cardzero', then link-ping a peer.
Usage: cardzero-test.py <peer lxmf hash> [pings] [stay_s]"""
import RNS, LXMF, sys, time, os
peer = bytes.fromhex(sys.argv[1]); n = int(sys.argv[2]) if len(sys.argv) > 2 else 3
stay = int(sys.argv[3]) if len(sys.argv) > 3 else 0
base = os.path.expanduser("~/cardzero-test"); os.makedirs(base, exist_ok=True)
r = RNS.Reticulum()
idp = base + "/identity"
ident = RNS.Identity.from_file(idp) if os.path.exists(idp) else RNS.Identity()
if not os.path.exists(idp): ident.to_file(idp)
router = LXMF.LXMRouter(identity=ident, storagepath=base + "/lxmf")
dest = router.register_delivery_identity(ident, display_name="cardputer")
router.register_delivery_callback(lambda m: print(time.strftime("%H:%M:%S"), "LXMF IN from", m.source_hash.hex(), m.content_as_string(), flush=True))
dest.set_link_established_callback(lambda l: print(time.strftime("%H:%M:%S"), "INCOMING link established (someone pinged us)", flush=True))
print("our LXMF address:", dest.hash.hex(), flush=True)
router.announce(dest.hash); print(time.strftime("%H:%M:%S"), "announced", flush=True)
time.sleep(5)
if not RNS.Transport.has_path(peer):
    RNS.Transport.request_path(peer); t = time.time()
    while not RNS.Transport.has_path(peer) and time.time() - t < 30: time.sleep(0.2)
print("path:", RNS.Transport.has_path(peer), "hops:", RNS.Transport.hops_to(peer), flush=True)
pid = RNS.Identity.recall(peer)
for i in range(n):
    if pid is None: print("no identity for peer"); break
    out = RNS.Destination(pid, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery")
    st = {"ok": None}; t0 = time.time()
    l = RNS.Link(out, established_callback=lambda l: st.update(ok=True), closed_callback=lambda l: st.update(ok=st["ok"] or False))
    l.track_phy_stats(True)
    while st["ok"] is None and time.time() - t0 < 30: time.sleep(0.05)
    if st["ok"]:
        time.sleep(0.3)
        print(time.strftime("%H:%M:%S"), "ping %d OK rtt %.0f ms  rssi %s snr %s" % (i+1, l.rtt*1000, l.get_rssi(), l.get_snr()), flush=True)
        l.teardown()
    else:
        print(time.strftime("%H:%M:%S"), "ping %d FAILED (%.0f s)" % (i+1, time.time()-t0), flush=True)
    time.sleep(4)
if stay: print("staying %d s for incoming pings" % stay, flush=True); time.sleep(stay)
