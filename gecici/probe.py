import html, io, re, sys, time, pathlib
import requests, pypdf
UA = {"User-Agent": "arsgor-ilan-takip/1.0 (kisisel ilan bildirim betigi)"}
out = pathlib.Path("out"); out.mkdir(exist_ok=True)
for d in sys.argv[1:]:
    y, m = d[:4], d[4:6]
    base = f"https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/{y}/{m}/"
    t = requests.get(base + f"{d}-4.htm", headers=UA, timeout=40).content.decode("windows-1254", "replace")
    for href, ic in re.findall(r'(?is)<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', t):
        ad = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", ic))).strip()
        if "niversite" not in ad:
            continue
        dosya = href.rsplit("/", 1)[-1]
        r = requests.get(base + dosya, headers=UA, timeout=60)
        try:
            metin = "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(io.BytesIO(r.content)).pages)
        except Exception as e:
            metin = f"HATA {e}"
        (out / (dosya + ".txt")).write_text(ad + "\n" + metin)
        print(dosya, ad, len(metin))
        time.sleep(1)
