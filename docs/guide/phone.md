# Can I use it from my phone?

Yes, in the same home network. Pair the phone once with a code, and then answer questions and move cards on it as on
your computer.

```{picture} phone
"Needs you" on a phone: a card with questions, and choices that are large enough to tap.
```

## Pair your phone

1. **Find your computer's address** in your network, such as `192.0.2.10`. Your system's network settings show it.
2. **Start t3rig with it,** instead of plain `t3rig run`:

   ```sh
   t3rig run --host 192.0.2.10
   ```

3. **Get a code** in a second terminal, in the project's folder:

   ```sh
   t3rig pair
   ```

4. **Open the address it shows** on the phone, and enter the code. Then bookmark the page.

```{picture} pair
The page "Pair this device" on a phone, with a field for the code and the button "Pair".
```

A code works once, for 10 minutes. The phone stays paired until you remove it or don't use it for 90 days. Another computer is
paired in the same way.

If the page doesn't open, your computer's firewall probably blocks it. It must let port 8765 through.

## What it may do

A {term}`paired device` can do what you can do on your computer: answer, move cards to Ready, pause, and change settings. There's one exception:
it can't let an agent do more than before.

So **whoever holds the phone can start work in your name**. There's no further password. If you lose it, remove it on the page
"Settings", under "Paired devices". That works at once.

To merge, use GitLab or GitHub on the phone. "Needs you" links there. If you have [a lead](lead.md) that asks you whether to merge, you can
answer that on the phone too.

## From somewhere else

The connection isn't encrypted, so use it only in a network that you trust. From elsewhere, use a VPN into your home network, or T3 itself.
Never open the port to the internet.

**To look something up:** [paired devices](../tasks.md#paired-devices), also with t3rig as a service, and
[what the network address doesn't protect against](../permissions.md#network-address).
