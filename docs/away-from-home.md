# Away from home

At home, phones reach the server at its home address. To read anywhere else, the server needs a second, away
address, and you tell the console what it is: **Setup**, **Away from Home**, **My Address** (or **Change** beside
Addresses). The app then switches by itself:

```mermaid
flowchart LR
  app["Panelhouse app"] -->|"1. home address, on your Wi-Fi"| server["Panelhouse server"]
  app -.->|"2. away address, when home doesn't answer"| reach["Tailscale, a tunnel or a proxy"]
  reach -.-> server
```

The server needs two addresses away from home, like at home: one for the server (port 4567) and one for the feed
(port 4580). Pick one of the ways below.

| | Tailscale | Cloudflare Tunnel | Your own reverse proxy |
|---|---|---|---|
| Who can reach it | Only your devices, and people you add to your tailnet | Anyone with the address (they still need an invite) | Anyone with the address |
| Needs | The Tailscale app on the server and on every phone | A domain on Cloudflare | A domain, an open port, a certificate |
| Opens a port on your router | No | No | Yes |

## Tailscale

[Tailscale](https://tailscale.com) puts your devices on a private network of their own, wherever they are.

1. Install Tailscale on the server's computer and sign in. (On a Synology, it's in Package Center.)
2. Install Tailscale on each iPhone and iPad that reads away from home, with the same account.
3. In the Tailscale admin console, find the server's address: a `100.x.y.z` address, or its MagicDNS name such
   as `nas.tail1234.ts.net`.
4. On the Panelhouse console: **Setup**, **Away from Home**, **My Address**:
   - Server: `http://100.x.y.z:4567`
   - Feed: `http://100.x.y.z:4580`

The console's check may not reach a Tailscale address from inside Docker. If it says it can't, but the address is
right, tap **Save Anyway**.

To give someone else access, [share the machine](https://tailscale.com/kb/1084/sharing) with them in Tailscale,
then invite them in Panelhouse as usual.

## Cloudflare Tunnel

[Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) gives the
server public `https://` addresses on your own domain, without opening a port on your router.

1. In the Cloudflare dashboard, go to **Zero Trust**, **Networks**, **Tunnels**, and create a tunnel. Run the
   connector Cloudflare shows on the server's computer. The Docker one looks like:

   ```sh
   docker run -d --name cloudflared --restart unless-stopped cloudflare/cloudflared:latest \
     tunnel --no-autoupdate run --token <your tunnel token>
   ```

2. Add two **public hostnames** to the tunnel, with the server's home address as the service:

   | Public hostname | Service |
   |---|---|
   | `manga.example.com` | `HTTP` `192.168.1.10:4567` |
   | `manga-feed.example.com` | `HTTP` `192.168.1.10:4580` |

3. On the Panelhouse console: **Setup**, **Away from Home**, **My Address**:
   - Server: `https://manga.example.com`
   - Feed: `https://manga-feed.example.com`

Don't put Cloudflare Access (a login page) in front of these addresses: the app can't sign in to it. Panelhouse
checks every request itself.

## Your own reverse proxy

Any reverse proxy works: two sites, each passing everything on to one port. With
[Caddy](https://caddyserver.com), which also gets the certificates:

```
manga.example.com {
	reverse_proxy 192.168.1.10:4567
}

manga-feed.example.com {
	reverse_proxy 192.168.1.10:4580
}
```

Then on the console: **My Address** with `https://manga.example.com` and `https://manga-feed.example.com`.

With nginx, pass the `Upgrade` and `Connection` headers through on the server's site, so Suwayomi's web page keeps
its live updates.

If phones should also use the proxy at home, set `PUBLIC_SERVER_URL` and `PUBLIC_FEED_URL` in `.env` to the
addresses they should use at home.

## Before it's on the internet

With Cloudflare Tunnel or a proxy, anyone can find the address. The server address refuses anything without a
device key or the console's login, and wrong passwords are limited per address. The feed address is open, like a
public page: it serves Home's rows (the
sources' popular titles and their covers, not your library) and the step where a device trades its one-use code for
a key, which limits wrong guesses per address. Nothing else in its folder is served. Also:

- Give the console a strong password of its own (the setup's **Password** step).
- Use `https://` addresses, so the login and keys aren't sent in the clear.
- Remove people and devices you no longer use ([People](people.md)).
