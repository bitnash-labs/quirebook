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
qb serve --remote --host ADDRESS --allow-host NAME --tls-cert NAME.crt --tls-key NAME.key
```

- `--host` is the address to listen on. **Without it Quirebook still listens only on `127.0.0.1`**, so no other
  device can reach it. Use the machine's address on the private network (with Tailscale: `tailscale ip -4`).
- `--allow-host` is the name devices use to reach it; requests for any other name are refused.
- `--tls-cert` and `--tls-key` turn on HTTPS, which the *read and run* permission needs.

The [step-by-step with Tailscale](#step-by-step-with-tailscale) below gets you all three.

1. **Access key** (`qb remote key`, or **Create key** on Machines): used only to sign in.
2. Every browser that signs in becomes a **device**, with its own name and token (a cookie). The key does not stay in the browser.
   - **Easier: a QR code.** `qb remote qr` prints one in the terminal, and **Machines → Sign in a device
     with a QR code** shows one on screen. Scan it with the phone: it opens the sign-in page with no key to type.
     If Quirebook is [installed as an app](01-getting-started.md#open-it-from-an-icon) on the phone, use
     **Scan the QR code** on the app's own sign-in page instead: the phone's camera app would open the link
     in the browser, and on an iPhone the app does not share the browser's sign-in. The button needs HTTPS
     (browsers allow the camera only there).
     The code in it works **once, within 10 minutes**, so a photo of it taken later is useless; it is also
     cancelled by *Sign all out* and by a new key.
   - `qb serve --remote` prints neither the key nor a QR code, because what a start prints ends up in
     scrollback, logs and copy-pastes. Add `--qr` if you want a QR code at start anyway.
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

## Step by step with Tailscale

[Tailscale](https://tailscale.com) joins your devices in a private network: each one gets a fixed name and
reaches the others from anywhere, encrypted, without opening ports on your router. The personal plan is free.
It is not the same as a VPN service such as ExpressVPN or NordVPN, which takes you out to the internet but
does not connect your devices to each other.

Tailscale goes on **every device** that must reach Quirebook: the machine running it, your phone, your laptop.

> **On a work computer, ask your IT first.** Tailscale is a VPN: many companies do not allow one on their
> machines, and it would join the company's network to your private one.

### 1. On the machine running Quirebook (Linux, or WSL)

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo systemctl enable --now tailscaled
sudo tailscale up --hostname=qb-home        # opens a link: sign in (Google, GitHub, Microsoft, Apple…)
sudo tailscale set --operator=$USER         # so the next commands need no sudo
tailscale status                            # qb-home and its 100.x.y.z address
```

On WSL, install Tailscale **inside WSL, not on Windows**, and not on both: the two would clash. WSL needs
systemd (`[boot] systemd=true` in `/etc/wsl.conf`, the default on recent Ubuntu).

### 2. Turn on HTTPS certificates

In the admin console, on the [DNS page](https://login.tailscale.com/admin/dns): **MagicDNS** on, and
**HTTPS Certificates → Enable**.

> **The certificate's name becomes public.** Every HTTPS certificate is written in public logs (Certificate
> Transparency) that anyone can search. Before creating it, check the full name: the machine name you chose
> (`qb-home`) and your tailnet's name (`tail1234.ts.net`, random unless you changed it) should not say who you are.

### 3. Create the certificate

```bash
NAME=$(tailscale status --json | python3 -c "import json,sys; print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))")
echo $NAME                                  # e.g. qb-home.tail1234.ts.net: check it first
mkdir -p ~/.config/quirebook/tls && cd ~/.config/quirebook/tls
tailscale cert --cert-file qb.crt --key-file qb.key "$NAME"
chmod 600 qb.key
```

The first time it can take a minute or two. If you ran it with `sudo`, the files belong to root and Quirebook
stops with *Permission denied*: `sudo chown $USER:$USER qb.crt qb.key`. The certificate lasts 90 days: run the
same command again, then restart `qb serve`.

### 4. Start Quirebook

```bash
qb serve --remote --host "$(tailscale ip -4)" --allow-host "$NAME" \
  --tls-cert ~/.config/quirebook/tls/qb.crt --tls-key ~/.config/quirebook/tls/qb.key
```

Listening on the Tailscale address only, it cannot be seen from your home or office network.

### 5. On the phone

Install the Tailscale app, sign in with **the same account** and turn it on. Then, in another terminal on the
machine:

```bash
qb remote qr
```

Scan the QR code with the phone and choose the device's name and *read only* or *read and run*. You do this
once per device: it stays signed in as long as you use it at least every 14 days.

### If the phone cannot reach it

| What you see | What to do |
|---|---|
| *This site can't be reached*, `DNS_PROBE_FINISHED_NXDOMAIN` | The phone cannot resolve the `.ts.net` name. In the Tailscale app turn on **Use Tailscale DNS**; in Chrome turn off **Use secure DNS**; in Android settings set **Private DNS** to off or automatic. Then turn Tailscale off and on again |
| It works with the 100.x address but not with the name | Same as above: the network is fine, the name is not resolved. (With the address Quirebook answers *host not allowed*: that is expected) |
| Nothing at all | Is Tailscale on, on the phone? Only one VPN app can be active at a time: another VPN turns Tailscale off |
| The page works from the phone but not from the PC's browser | That PC is not in your tailnet (Tailscale runs only inside WSL, for example). On the PC use the local Quirebook: `http://127.0.0.1:8765` |
| *Permission denied* when starting | The certificate files belong to root: see step 3 |

### Local and remote together

`qb serve --remote --host <Tailscale address>` listens only on that address, so for this PC's own browser run
a second, ordinary `qb serve` alongside it. Both use port 8765 on different addresses and share the same data:

```bash
qb serve                                    # this PC: http://127.0.0.1:8765
qb serve --remote --host "$(tailscale ip -4)" --allow-host "$NAME" --tls-cert … --tls-key …   # other devices
```

A browser terminal belongs to the server that opened it: a session opened from the phone shows on the PC as
*open elsewhere* (you can move it or open a copy), and the other way round.

## Seeing other machines from here

**Machines → + Add a machine** (or `qb remote add office https://office.tailnet.ts.net:8765 <key>`)
shows here the open sessions and pending tasks of another Quirebook server, with links to open them there.
A server that connects with the key can only read.

## This machine

At the top of **Machines** is this machine's name (**Rename**, `qb machine name`), which appears on shared cards.
At the bottom, **Where your data goes** sums up where your data goes ([Maintenance](13-maintenance.md)).
