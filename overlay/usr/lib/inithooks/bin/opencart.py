#!/usr/bin/python3
"""Set OpenCart admin password, email and domain to serve

Option:
    --pass=     unless provided, will ask interactively
    --email=    unless provided, will ask interactively
    --domain=   hostname or IP address visitors use to open the store;
                unless provided, will ask interactively
"""

import sys
import getopt
import ipaddress
import os
import re
from urllib.parse import urlsplit
from libinithooks import inithooks_cache

from libinithooks.dialog_wrapper import Dialog
from mysqlconf import MySQL
import subprocess


def usage(s=None):
    if s:
        print("Error:", s, file=sys.stderr)
    print("Syntax: %s [options]" % sys.argv[0], file=sys.stderr)
    print(__doc__, file=sys.stderr)
    sys.exit(1)


def store_address(value):
    """Validate the HTTPS authority used by visitors to the store."""
    error = "Enter the hostname or IP address people use to open the store."
    value = value.strip()
    if value.upper() == 'DEFAULT':
        return None, error
    try:
        address = urlsplit(value if '://' in value else '//' + value)
        host, port = address.hostname, address.port
    except ValueError:
        return None, error
    if (not host or port == 0 or address.scheme not in ('', 'https') or
            address.username or address.password or address.path not in ('', '/') or
            address.query or address.fragment):
        return None, error
    host = host.lower().rstrip('.')
    if host in ('localhost', 'example.com', 'www.example.com'):
        return None, error
    try:
        ip = ipaddress.ip_address(host)
        host = f'[{ip}]' if ip.version == 6 else str(ip)
    except ValueError:
        if (len(host) > 253 or not all(re.fullmatch(
                r'(?!-)[a-z0-9-]{1,63}(?<!-)', label) for label in host.split('.'))):
            return None, error
    return host + (f':{port}' if port and port != 443 else ''), None


def update_configuration(path, pattern, replacement):
    """Replace required settings without interpreting the address as sed code."""
    with open(path, encoding='utf-8') as source:
        contents = source.read()
    contents, count = re.subn(pattern, replacement, contents, flags=re.MULTILINE)
    if not count:
        raise RuntimeError(f'Expected configuration was not found in {path}')
    with open(path, 'w', encoding='utf-8') as target:
        target.write(contents)


def main():
    try:
        opts, args = getopt.gnu_getopt(sys.argv[1:], "h",
                                       ['help', 'pass=', 'email=', 'domain='])
    except getopt.GetoptError as e:
        usage(e)

    password = ""
    email = ""
    domain = ""
    for opt, val in opts:
        if opt in ('-h', '--help'):
            usage()
        elif opt == '--pass':
            password = val
        elif opt == '--email':
            email = val
        elif opt == '--domain':
            domain = val

    if not password:
        d = Dialog('TurnKey Linux - First boot configuration')

        password = d.get_password(
            "OpenCart Password",
            "Enter new password for the OpenCart 'admin' account.")

    if not email:
        if 'd' not in locals():
            d = Dialog('TurnKey Linux - First boot configuration')

        m = MySQL()
        users = m.execute(
            'SELECT email FROM opencart.oc_user WHERE username="admin"',
            output=True,
        )
        current_email = users[0]['email'] if users and users[0]['email'] else ''
        email = d.get_email(
            "OpenCart Email",
            "Enter email address for the OpenCart 'admin' account.",
            current_email or "admin@example.com")

    if domain.upper() == 'DEFAULT' and os.environ.get('_TURNKEY_INIT') and sys.stdin.isatty():
        domain = ''
    if not domain:
        if 'd' not in locals():
            d = Dialog('TurnKey Linux - First boot configuration')
        current, _ = store_address(inithooks_cache.read('APP_DOMAIN') or '')
        while True:
            value = d.get_input(
                "OpenCart address",
                "Enter the hostname or IP address customers will use to open "
                "the store. Change it later in Advanced Menu > Reconfigure.",
                current or '')
            domain, error = store_address(value)
            if not error:
                break
            d.error(error)
    else:
        domain, error = store_address(domain)
        if error:
            print('Invalid OpenCart address: ' + error, file=sys.stderr)
            sys.exit(1)

    store = 'https://' + domain + '/'
    admin = store + 'turnkey_admin/'
    update_configuration('/var/www/opencart/config.php',
        r"('HTTPS?_SERVER',\s*)'[^']*'", lambda match: match.group(1) + repr(store))
    update_configuration('/var/www/opencart/turnkey_admin/config.php',
        r"('HTTPS?_SERVER',\s*)'[^']*'", lambda match: match.group(1) + repr(admin))
    update_configuration('/var/www/opencart/turnkey_admin/config.php',
        r"('HTTPS?_CATALOG',\s*)'[^']*'", lambda match: match.group(1) + repr(store))
    apache_conf = "/etc/apache2/sites-available/opencart.conf"
    update_configuration(apache_conf, r'^(\s*RewriteRule\s+\^/\(\.\*\)\s+)https://\S+',
        lambda match: match.group(1) + store + '$1')
    update_configuration(apache_conf, r'^(\s*RewriteCond\s+%\{HTTP_HOST\}\s+)!\^.*\$',
        lambda match: match.group(1) + '!^' + re.escape(domain) + '$')
    subprocess.run(["service", "apache2", "restart"], check=True)

    password_hash = subprocess.run(
        ["php", "-r", "echo password_hash(stream_get_contents(STDIN), PASSWORD_DEFAULT);"],
        input=password,
        text=True,
        check=True,
        capture_output=True,
    ).stdout

    m = MySQL()
    # Keep the default store contact/sender aligned with the administrator
    # while preserving an independently configured store address.
    m.execute(
        'UPDATE opencart.oc_setting SET value=%s '
        'WHERE store_id=0 AND code="config" AND `key`="config_email" '
        'AND (value=%s OR value=(SELECT email FROM opencart.oc_user '
        'WHERE username="admin"))',
        (email, 'admin@example.com'),
    )
    m.execute('UPDATE opencart.oc_user SET email=%s WHERE username="admin"', (email,))
    m.execute('UPDATE opencart.oc_user SET password=%s WHERE username="admin"', (password_hash,))
    inithooks_cache.write('APP_EMAIL', email)
    inithooks_cache.write('APP_DOMAIN', domain)

if __name__ == "__main__":
    main()
