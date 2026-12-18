"""Faz 0: Databricks serverless ortamından dış erişim testi.

Serverless job olarak çalışır (bkz. run_net_probe.sh). Her alan adı için DNS, TLS ve
basit bir HTTPS GET dener; sonucu satır başına bir JSON olarak stdout'a yazar. Yalnızca
standart kütüphane kullanır; anahtar ya da kişisel bilgi göndermez.
"""

import json
import socket
import ssl
import sys
import urllib.error
import urllib.request

DEFAULT_HOSTS = [
    "evds3.tcmb.gov.tr",
    "data.sec.gov",
    "api.stlouisfed.org",
    "www.kap.org.tr",
    "query1.finance.yahoo.com",
    "pypi.org",
    "www.tsb.org.tr",
    "veriportali.tuik.gov.tr",
    "www.odmd.org.tr",
    "www.tefas.gov.tr",
    "scanner.tradingview.com",
    "stooq.com",
]
USER_AGENT = "finans-radar-net-probe/0.1"
TIMEOUT = 15


def probe(host: str) -> dict:
    result = {"host": host, "dns": None, "tls": None, "http_status": None, "error": None}
    try:
        result["dns"] = socket.getaddrinfo(host, 443)[0][4][0]
    except OSError as exc:
        result["error"] = f"dns: {exc}"
        return result
    try:
        context = ssl.create_default_context()
        with (
            socket.create_connection((host, 443), timeout=TIMEOUT) as sock,
            context.wrap_socket(sock, server_hostname=host) as tls,
        ):
            result["tls"] = tls.version()
    except OSError as exc:
        result["error"] = f"tls: {exc}"
        return result
    request = urllib.request.Request(f"https://{host}/", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            result["http_status"] = response.status
    except urllib.error.HTTPError as exc:
        # 403/404 de "ağ açık" demektir: sunucuya ulaşıldı.
        result["http_status"] = exc.code
    except OSError as exc:
        result["error"] = f"http: {exc}"
    return result


def main(argv: list[str]) -> int:
    hosts = argv[1:] or DEFAULT_HOSTS
    for host in hosts:
        print(json.dumps(probe(host), ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
