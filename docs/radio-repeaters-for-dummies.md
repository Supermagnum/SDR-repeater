# Radio repeaters for dummies

A plain-language introduction. No prior radio knowledge assumed. For frequencies and services inside this project’s hardware ranges, see also [method-of-operation.md §2](method-of-operation.md#2-radio-bands-and-services). For the full system design, see the main [README](../README.md).

---

## 1. What problem does a repeater solve?

Two people with handheld radios on the ground often **cannot hear each other**, even a few kilometres apart. Hills, buildings, and the curvature of the Earth block the signals. VHF and UHF radio (the bands this project uses) mostly travel in **line of sight**: if you cannot see the other station (roughly), you often cannot talk to them.

A **repeater** sits somewhere high — a hilltop, a tower, a tall building — with a good antenna. It **hears** the weak handheld on one frequency and **retransmits** the same conversation on another frequency at higher power from that high site. Both users talk to the mountain; the mountain talks to both of them. Range jumps from a few kilometres to tens of kilometres (sometimes more).

```text
  Handheld A  ----weak---->  [REPEATER on a hill]  ----strong---->  Handheld B
  Handheld A  <---strong---- [REPEATER on a hill]  <---weak------  Handheld B
```

That is the whole idea.

---

## 2. Words you will see

| Term | Meaning |
|------|---------|
| **Frequency** | How fast the radio wave oscillates, measured in **MHz** (megahertz). Different services are assigned different slices of the spectrum. |
| **Band** | A named range of frequencies (for example “2 metre band” or “70 cm band”). |
| **VHF** | Very High Frequency — here, roughly the **130–175 MHz** hardware range. |
| **UHF** | Ultra High Frequency — here, roughly the **400–480 MHz** hardware range. |
| **Channel** | A specific frequency (or pair of frequencies) people agree to use. |
| **Simplex** | Everyone transmits and receives on the **same** frequency. Only one person can talk at a time; you cannot hear the repeater’s output while you transmit. |
| **Duplex / half-duplex via a repeater** | You **transmit on one frequency** and **listen on another**. That is how almost all voice repeaters work. |
| **Offset** | The fixed gap between the frequency you transmit to the repeater and the frequency the repeater transmits back to you. |
| **Licence** | Legal permission to transmit. Most bands need one; a few short-range services are licence-exempt (for example PMR446 in much of Europe). |
| **SDR** | Software-defined radio: the radio’s behaviour (demodulation, linking, modes) is mostly done in software on a computer, not only in fixed chips. |

---

## 3. How a classic voice repeater works

1. You set your radio to the repeater’s **output** frequency (what you listen to) and the matching **input** frequency (what you transmit), often by programming an “offset”.
2. When you press the talk button (**PTT**, push-to-talk), your radio sends to the repeater’s **input**.
3. The repeater’s receiver hears you, and its transmitter sends your voice out on the **output** frequency.
4. Everyone else listens on that output frequency. When you release PTT, you hear them the same way.

The repeater must not transmit on the same frequency it is receiving on for that conversation, or it would deafen itself. That is why input and output are separated by an **offset** (for example 600 kHz on many European 2 m amateur repeaters, or 2 MHz-class offsets on some 70 cm plans — exact numbers are local).

At a professional or amateur site, a **duplexer** (a sharp filter box) often lets one antenna both receive and transmit at once on that frequency pair.

---

## 4. What “2 metre” and “70 cm” mean

Radio amateurs name bands by **wavelength**, not only by MHz:

| Nickname | Approx. frequency (Region 1 examples) | Wavelength idea |
|----------|----------------------------------------|-----------------|
| **2 metre (2 m)** | about **144–146 MHz** | Radio wave about 2 metres long |
| **70 centimetre (70 cm)** | about **430–440 MHz** (this project’s Norway-oriented plan uses a slice around **432–438 MHz**) | Wave about 70 cm long |

Shorter wavelength (higher frequency) tends to behave a bit more “optic-like”: great with clear paths and good antennas, more blocked by terrain. Both bands are workhorses for local and regional voice.

This project’s RF modules can tune wider hardware ranges (**130–175 MHz** and **400–480 MHz**) so the same board family can also reach other services in those spans (marine VHF, business radio, PMR446, and so on) when licensed and configured for them. Details: [method-of-operation.md §2](method-of-operation.md#2-radio-bands-and-services).

---

## 5. Who uses repeaters?

- **Amateur radio** — hobbyists, clubs, emergency-volunteer groups; open or semi-open repeaters; digital voice and linked networks.
- **Public safety** — police, fire, ambulance (usually private, licensed, often digital/encrypted).
- **Business and utilities** — fleets, sites, power and water companies.
- **Maritime** — ships and coast stations on marine VHF (mostly ship radio, not always “a hilltop repeater”, but same VHF ideas).
- **Everyday licence-exempt** — short-range walkie-talkies such as **PMR446** (Europe); those are usually simplex and low power, not big hilltop machines.

This open SDR project is aimed first at **amateur 2 m / 70 cm** style repeaters and linked networks, running on Linux with open hardware where possible.

---

## 6. Simplex vs talking through a repeater

| Mode | What you do | When it works |
|------|-------------|----------------|
| **Simplex** | Both radios on one frequency | Short range, clear path, same building or open field |
| **Via repeater** | Transmit on input, listen on output | When you need the hilltop to relay you |

If you are “on the repeater” and someone answers, you are usually **not** hearing their handheld directly — you are hearing the **repeater’s transmitter**.

---

## 7. Analog FM vs digital voice (very short)

- **Analog FM** — classic “radio sound”; simple; still very common on amateur repeaters.
- **Digital voice** (for example DMR, M17, and others) — voice turned into data; can include call IDs, better weak-signal behaviour in some modes, and network linking. Needs matching radios or an SDR software path.

This system is an **SDR repeater**: the module turns radio into digital samples (IQ); Linux software can demodulate, decide who is talking, apply rules, and retransmit — including different modes as the software grows.

---

## 8. What this project is (one paragraph)

The **SDR Multiband Repeater** is a rack of plug-in radio modules on a shared backplane, plus a Linux computer. Each module covers VHF or UHF in the ranges above, with a power amplifier, filters, and monitoring (SWR, temperature). The computer runs the “brains”: receive processing, repeater logic, and optional links to other sites over the internet or a private IP network. Hardware how-to: [method-of-operation.md](method-of-operation.md). System design: [README](../README.md).

---

## 9. What you need before you transmit

1. **Know the law** where the antenna sits — frequency, power, licence class, and identification rules.
2. **Use the correct offset and tones** (many repeaters require a sub-audible access tone so random noise does not key them).
3. **Do not** key a transmitter into a bad antenna; this project’s modules watch reflected power (SWR) for that reason.
4. Start by **listening** on the output frequency. Understand the local culture and emergency rules before talking.

---

## 10. Where to read next

| Doc | Contents |
|-----|----------|
| [method-of-operation.md](method-of-operation.md) | Bands/services tables, backplane, modules, SWR, buses, EEPROM |
| [README](../README.md) | Full system architecture, software, power, networking |
| [RF-modules.md](RF-modules.md) | Module and RFIC specification detail |
| [PCB/README.md](../PCB/README.md) | Module RF paths and TX/RX sequencing |
