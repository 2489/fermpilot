# Security

FermPilot is a hobby project of one person, with no promise of support or of a time to answer.

**To report a problem**: on GitHub, *Security*, **Report a vulnerability**. It stays private. Please do not open an issue for it.

Only the newest version is looked after.

**How it is meant to be used.** The Pi stands behind a home router with no port opened on it. The page answers only to devices with a certificate that you made, and from outside only through your own Tailscale network. SSH works
with a key and at home only. Anything looser than that is not how it was tested.

**What to keep to yourself**: the folder `.fermctl` in your user folder and on the Pi, the authority's key and its passphrase, the ITC's key, the visitors' key, a card image and the database. None of them belongs in an issue.
