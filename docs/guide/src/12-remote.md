# Remote access

By default `qb serve` only answers this computer. This is how you reach it from other devices,
for example your phone or another PC.

![Machines: this machine, remote access, other machines](../img/34-machines.png)

## The simplest way: an SSH tunnel

```bash
ssh -L 8765:127.0.0.1:8765 server      # then open http://127.0.0.1:8765 on your PC
```

An SSH tunnel counts as the machine's own browser: no key and no setup needed.

## Real remote access

```bash
qb serve --remote --allow-host server.tailnet.ts.net
qb serve --remote --allow-host NAME --tls-cert NAME.crt --tls-key NAME.key    # HTTPS (e.g. tailscale cert NAME)
```

1. **Access key** (`qb remote key`, or **Create key** on Machines): used only to sign in.
2. Every browser that signs in becomes a **device**, with its own name and token (a cookie). The key does not stay in the browser.
   - **Easier: a QR code.** `qb serve --remote` prints one at start, `qb remote qr` prints a new one, and
     **Machines → Sign in a device with a QR code** shows one on screen. Scan it with the phone: it opens the
     sign-in page with no key to type. The code in it works **once, within 10 minutes**, so a photo of it taken
     later is useless; it is also cancelled by *Sign all out* and by a new key.
3. When signing in you choose the permission:
   - **read only** (default): sessions, Board, costs;
   - **read and run**: browser terminal, starting Claude and any change. **It needs HTTPS.**
     Over plain HTTP a device can only read, unless the server runs with `--allow-http-run`, to use only on
     a network that is already encrypted, like Tailscale or WireGuard.
4. A device unused for 14 days is signed out.
5. To manage devices:
   - **Machines → Sign out** (or `qb remote revoke NAME`) signs one out;
   - `qb remote revoke --all` signs them all out;
   - `qb remote key --new` changes the key and signs everybody out.

Only the listed host names are accepted (**Allowed host names**, `qb remote allow-host`).

> A device with the *run* permission has full control of Claude Code on that machine.
> Use remote access only on a private network.

## Seeing other machines from here

**Machines → + Add a machine** (or `qb remote add office https://office.tailnet.ts.net:8765 <key>`)
shows here the open sessions and pending tasks of another Quirebook server, with links to open them there.
A server that connects with the key can only read.

## This machine

At the top of **Machines** is this machine's name (**Rename**, `qb machine name`), which appears on shared cards.
At the bottom, **Where your data goes** sums up where your data goes ([Maintenance](13-maintenance.md)).
