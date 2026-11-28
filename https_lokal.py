"""HTTPS für den iPad-Test im Heimnetz (ipad_test.bat).

Das iPad gibt das Mikrofon („Ipi live“) nur auf https-Seiten frei, und ein bloß selbst unterschriebenes
Zertifikat lässt Safari gar nicht erst zu. Deshalb legt dieses Modul eine kleine eigene Zertifizierungsstelle
(„Test-CA“) an und stellt damit das Server-Zertifikat für die Netz-Adressen des PCs aus (alles in data/https/,
nicht im Repo). Die Test-CA wird einmal auf dem iPad installiert und als vertrauenswürdig eingestellt –
dafür liefert `profil_server` sie samt Anleitung über einfaches http aus.
Nur für den lokalen Test; online übernimmt Coolify das echte Zertifikat.
"""
import datetime
import http.server
import ipaddress
import os
import socket
import threading


def adressen():
    """IPv4-Adressen des PCs im lokalen Netz (ohne WSL/Hyper-V-Adapter 172.16–31)."""
    gefunden = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('192.168.0.1', 9))          # schickt nichts – fragt nur, über welche Adresse es hinausginge
        gefunden.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            gefunden.add(info[4][0])
    except OSError:
        pass
    netz = [a for a in gefunden if ipaddress.ip_address(a).is_private and not a.startswith('127.')
            and not ipaddress.ip_address(a) in ipaddress.ip_network('172.16.0.0/12')]
    return sorted(netz)


def _jetzt():
    return datetime.datetime.now(datetime.timezone.utc)


def _schreiben(pfad, daten):
    with open(pfad, 'wb') as f:
        f.write(daten)


def _test_ca(ordner):
    """Eigene Zertifizierungsstelle – bleibt 10 Jahre gleich, damit das iPad sie nur einmal braucht."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    crt, key = os.path.join(ordner, 'test-ca.pem'), os.path.join(ordner, 'test-ca-schluessel.pem')
    if os.path.exists(crt) and os.path.exists(key):
        return (x509.load_pem_x509_certificate(open(crt, 'rb').read()),
                serialization.load_pem_private_key(open(key, 'rb').read(), None))
    schluessel = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Arbeitsblatt Test-CA (nur Heimnetz)')])
    ski = x509.SubjectKeyIdentifier.from_public_key(schluessel.public_key())
    ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
          .public_key(schluessel.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(_jetzt() - datetime.timedelta(days=1)).not_valid_after(_jetzt() + datetime.timedelta(days=3650))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                       key_encipherment=False, data_encipherment=False, key_agreement=False,
                                       encipher_only=False, decipher_only=False), True)
          .add_extension(ski, False)
          .sign(schluessel, hashes.SHA256()))
    _schreiben(key, schluessel.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                             serialization.NoEncryption()))
    _schreiben(crt, ca.public_bytes(serialization.Encoding.PEM))
    return ca, schluessel


def ca_pfad(ordner):
    return os.path.join(ordner, 'test-ca.pem')


def kontext(ordner):
    """(zertifikat, schluessel) für den Server – neu ausgestellt, wenn es fehlt, abläuft, eine Netz-Adresse
    nicht abdeckt oder nicht von der Test-CA stammt."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

    os.makedirs(ordner, exist_ok=True)
    ca, ca_schluessel = _test_ca(ordner)
    crt, key = os.path.join(ordner, 'zertifikat.pem'), os.path.join(ordner, 'schluessel.pem')
    ips = adressen() + ['127.0.0.1']
    if os.path.exists(crt) and os.path.exists(key):
        alt = x509.load_pem_x509_certificate(open(crt, 'rb').read())
        try:
            drin = {str(a) for a in alt.extensions.get_extension_for_class(x509.SubjectAlternativeName)
                    .value.get_values_for_type(x509.IPAddress)}
        except x509.ExtensionNotFound:
            drin = set()
        if (alt.issuer == ca.subject and alt.issuer != alt.subject and set(ips) <= drin
                and alt.not_valid_after_utc > _jetzt() + datetime.timedelta(days=7)):
            return crt, key

    schluessel = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    # Apple: höchstens 825 Tage (wir nehmen 1 Jahr), Vermerk „Server-Zertifikat“, Adressen im SAN.
    zert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ips[0])]))
            .issuer_name(ca.subject)
            .public_key(schluessel.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(_jetzt() - datetime.timedelta(days=1)).not_valid_after(_jetzt() + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')] +
                                                       [x509.IPAddress(ipaddress.ip_address(a)) for a in ips]), False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True, content_commitment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(schluessel.public_key()), False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_schluessel.public_key()), False)
            .sign(ca_schluessel, hashes.SHA256()))
    _schreiben(key, schluessel.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                             serialization.NoEncryption()))
    _schreiben(crt, zert.public_bytes(serialization.Encoding.PEM))
    return crt, key


_ANLEITUNG = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>iPad einrichten</title>
<style>body{{font:18px/1.5 -apple-system,system-ui,sans-serif;max-width:640px;margin:24px auto;padding:0 16px;color:#222}}
a.k{{display:inline-block;background:#1f6feb;color:#fff;padding:12px 18px;border-radius:10px;text-decoration:none;font-weight:600}}
li{{margin:8px 0}}code{{background:#eee;padding:1px 5px;border-radius:4px}}</style></head><body>
<h1>iPad einmalig einrichten</h1>
<p>Damit das Arbeitsblatt per https (und damit mit Mikrofon) läuft, braucht das iPad einmal die Test-Zertifizierungsstelle dieses PCs.</p>
<ol>
<li><a class="k" href="/test-ca.crt">Profil laden</a> &nbsp;→ „Zulassen“ tippen.</li>
<li><b>Einstellungen</b> öffnen → oben <b>„Profil geladen“</b> → <b>Installieren</b> (Code eingeben) → Installieren → Fertig.</li>
<li><b>Einstellungen → Allgemein → Info</b> → ganz unten <b>Zertifikatsvertrauenseinstellungen</b> →
„Arbeitsblatt Test-CA“ <b>einschalten</b> → Fortfahren.</li>
<li>Fertig – jetzt öffnen: {links}</li>
</ol>
<p style="color:#666;font-size:15px">Später entfernen: Einstellungen → Allgemein → VPN und Geräteverwaltung → „Arbeitsblatt Test-CA“ → Profil entfernen.</p>
</body></html>"""


def profil_server(ordner, port, https_port):
    """Kleiner http-Server (ohne Verschlüsselung) mit Anleitung und der Test-CA zum Installieren auf dem iPad."""
    links = ' '.join(f'<a href="https://{a}:{https_port}">https://{a}:{https_port}</a>' for a in adressen())
    seite = _ANLEITUNG.format(links=links).encode('utf-8')

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith('/test-ca.crt'):
                from cryptography import x509
                from cryptography.hazmat.primitives import serialization
                daten = x509.load_pem_x509_certificate(open(ca_pfad(ordner), 'rb').read()).public_bytes(serialization.Encoding.DER)
                typ = 'application/x-x509-ca-cert'
            else:
                daten, typ = seite, 'text/html; charset=utf-8'
            self.send_response(200)
            self.send_header('Content-Type', typ)
            self.send_header('Content-Length', str(len(daten)))
            self.end_headers()
            self.wfile.write(daten)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(('0.0.0.0', port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
