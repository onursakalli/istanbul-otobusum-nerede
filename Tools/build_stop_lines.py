#!/usr/bin/env python3
"""İETT servislerinden "duraktan geçen hatlar" tablosunu üretir.

Kullanım: python3 Tools/build_stop_lines.py [çıktı.json]   (varsayılan: App/Resources/StopLines.json)

İETT'nin durak → hat servisi yok, ama güzergah servisi boş hat koduyla bütün hatları tek yanıtta
veriyor (~31 MB, ~40 sn). Telefonlar için ağır olduğundan tablo merkezde, günde bir kez üretilir:
.github/workflows/stop-lines.yml çalıştırıp `data` dalına koyar, uygulama oradan indirir.
"""
import collections
import datetime
import http.client
import json
import pathlib
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

API = "https://api.ibb.gov.tr/iett/"
BUNDLED = pathlib.Path(__file__).resolve().parent.parent / "App/Resources/StopLines.json"
# İBB yarım yanıt dönerse sağlam listenin üzerine yazma (Aralık 2026: 780 hat, ~13.000 durak).
MIN_LINES, MIN_STOPS = 600, 10_000
RETRY_DELAYS = (120, 600, 1800)


def call(path, operation, parameter):
    """Parametresi boş bir SOAP çağrısı yapar; servis kapalıysa uzun aralıklarla yeniden dener."""
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
        f'<{operation} xmlns="http://tempuri.org/"><{parameter}></{parameter}></{operation}>'
        "</soap:Body></soap:Envelope>"
    )
    request = urllib.request.Request(API + path, body.encode(), {
        "Content-Type": "text/xml; charset=utf-8",
        "SOAPAction": f'"http://tempuri.org/{operation}"',
    })
    for delay in (*RETRY_DELAYS, None):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                return ET.fromstring(response.read())
        except (OSError, http.client.HTTPException, ET.ParseError) as error:
            if delay is None:
                raise
            print(f"{operation}: {error}; {delay} sn sonra yeniden denenecek", flush=True)
            time.sleep(delay)


def build(lines_xml, routes_xml, date):
    lines_json = next(e.text for e in lines_xml.iter() if e.tag.endswith("GetHat_jsonResult"))
    names = {line["SHATKODU"].strip(): line["SHATADI"].strip() for line in json.loads(lines_json)}

    # Güzergah servisi kaldırılmış hatları da döndürüyor; yalnızca güncel hat listesindekiler alınır.
    headsigns, stops = {}, collections.defaultdict(dict)
    for row in routes_xml.iter("Table"):
        line, direction, headsign, stop, order = (
            row.findtext(tag, "").strip() for tag in ("HATKODU", "YON", "YON_ADI", "DURAKKODU", "SIRANO"))
        if line in names and direction in ("G", "D") and stop.isdigit() and order.isdigit():
            headsigns.setdefault((line, direction), headsign)
            stops[line, direction][int(order)] = int(stop)

    keys = sorted(headsigns)
    return {
        "date": date,
        "lines": {line: names[line] for line in sorted({line for line, _ in keys})},
        "directions": [[line, direction, headsigns[line, direction]] for line, direction in keys],
        # Her yönün durakları, geçiş sırasıyla.
        "routes": [[stop for _, stop in sorted(stops[key].items())] for key in keys],
    }


def main():
    output = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else BUNDLED
    istanbul = datetime.timezone(datetime.timedelta(hours=3))
    result = build(
        call("UlasimAnaVeri/HatDurakGuzergah.asmx", "GetHat_json", "HatKodu"),
        call("ibb/ibb.asmx", "DurakDetay_GYY_wYonAdi", "hat_kodu"),
        datetime.datetime.now(istanbul).date().isoformat(),
    )
    stop_count = len({stop for route in result["routes"] for stop in route})
    summary = f"{len(result['lines'])} hat, {stop_count} durak, {result['date']}"
    if len(result["lines"]) < MIN_LINES or stop_count < MIN_STOPS:
        sys.exit(f"Eksik yanıt, liste yazılmadı: {summary}")
    output.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{summary}, {output.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
