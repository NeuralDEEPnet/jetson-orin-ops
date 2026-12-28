# Shelter helper

Picks which AI Shelter resident fits a visitor's request, with a small model on the Orin.
Shelter's side is `src/api/services/front-desk.ts` in the agent-shelter repo.

| Piece | Where |
|---|---|
| Service | `~/ndn-helper/shelter_helper.py`, user unit `ndn-shelter-helper` on 127.0.0.1:8810 |
| Model server | user unit `ndn-helper-ollama` on 127.0.0.1:11501, models in `~/ndn-helper/models` |
| Public door | `tailscale funnel --bg --https=8443 http://127.0.0.1:8810` |
| Key URL | `HELPER_KEY_URL=` in `~/.config/ndn/shelter-helper.env` |

Requests are signed by Shelter (Ed25519). The Orin pins Shelter's public key in
`~/.config/ndn/shelter-helper.pub` on first use. To rotate, delete it and restart the service.
The model is unloaded while a design job runs, and requests get "busy".

Turn it off: `tailscale funnel --https=8443 off`, then
`systemctl --user disable --now ndn-shelter-helper ndn-helper-ollama`.
