"""HTTPS für den iPad-Test im Heimnetz (ipad_test.bat).

Das iPad gibt das Mikrofon („Ipi live“) nur auf https-Seiten frei. Dafür stellt dieses Modul ein
selbst unterschriebenes Zertifikat für die Netz-Adressen des PCs aus (data/https/, nicht im Repo).
Das iPad warnt beim ersten Aufruf („Verbindung nicht privat“) – einmal „Website besuchen“ bestätigen.
Nur für den lokalen Test; online übernimmt Coolify das echte Zertifikat.
"""
import datetime
import ipaddress
import os
import socket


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


def kontext(ordner):
    """(zertifikat, schluessel) – legt beides neu an, wenn es fehlt oder eine Netz-Adresse nicht abdeckt."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    os.makedirs(ordner, exist_ok=True)
    crt, key = os.path.join(ordner, 'zertifikat.pem'), os.path.join(ordner, 'schluessel.pem')
    ips = adressen() + ['127.0.0.1']
    if os.path.exists(crt) and os.path.exists(key):
        alt = x509.load_pem_x509_certificate(open(crt, 'rb').read())
        try:
            drin = {str(a) for a in alt.extensions.get_extension_for_class(x509.SubjectAlternativeName)
                    .value.get_values_for_type(x509.IPAddress)}
        except x509.ExtensionNotFound:
            drin = set()
        try:
            alt.extensions.get_extension_for_class(x509.ExtendedKeyUsage)   # ältere Fassung ohne diesen Vermerk: neu ausstellen
            apple_ok = (alt.not_valid_after_utc - alt.not_valid_before_utc).days <= 397
        except x509.ExtensionNotFound:
            apple_ok = False
        if apple_ok and set(ips) <= drin and alt.not_valid_after_utc > datetime.datetime.now(datetime.timezone.utc):
            return crt, key

    schluessel = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Arbeitsblatt lokal')])
    jetzt = datetime.datetime.now(datetime.timezone.utc)
    zert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(schluessel.public_key()).serial_number(x509.random_serial_number())
            # Apple (iPad/Safari) lehnt Zertifikate ohne Weiter-Knopf ab, wenn sie länger als 398 Tage gelten
            # oder der Vermerk „Server-Zertifikat“ (serverAuth) fehlt.
            .not_valid_before(jetzt - datetime.timedelta(days=1)).not_valid_after(jetzt + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')] +
                                                       [x509.IPAddress(ipaddress.ip_address(a)) for a in ips]), False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True, content_commitment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(schluessel, hashes.SHA256()))
    open(key, 'wb').write(schluessel.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                                   serialization.NoEncryption()))
    open(crt, 'wb').write(zert.public_bytes(serialization.Encoding.PEM))
    return crt, key
