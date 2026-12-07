# Methods

This page documents the signal processing, scoring and timing math inside AirScriber.
Each section names the source file that implements it.

## Pipeline overview

1. Audio arrives from the sound card in 50 ms blocks.
2. A speech-band filter removes hum and hiss.
3. The squelch detector cuts the stream into transmissions.
4. Each transmission is resampled to 16 kHz and stored as Opus audio.
5. Whisper transcribes it, and a set of tests decides whether it holds speech.
6. The callsign parser and the language model read the transcript.
7. Heard callsigns are scored against live ADS-B traffic.
8. Consecutive transmissions are grouped into conversations.

## Level measurement

Source: `airscriber/audio.py`

Each block of $N$ samples $x_1 \ldots x_N$ gets a root-mean-square level.

$$\mathrm{RMS} = \sqrt{\frac{1}{N}\sum_{i=1}^{N} x_i^2}$$

The level in decibels relative to full scale follows from it.

$$L = 20 \log_{10}(\max(\mathrm{RMS}, 10^{-10}))\ \mathrm{dBFS}$$

A full-scale sine reads about −3 dBFS.
Digital silence reads −200 dBFS, and the meter clamps it to its lower edge.

## Speech-band filter

Source: `airscriber/audio.py`

Every block passes through an 8th-order Butterworth band-pass filter from 300 to 3400 Hz.
That band matches the voice channel of AM airband radio.
The filter runs as cascaded second-order sections (SOS) for numerical stability.
Filter state carries from block to block.
Block edges therefore leave no clicks.

Inexpensive USB sound cards often add mains hum at 60 or 120 Hz and hiss above 10 kHz.
The filter removes both before detection.
Squelch decisions therefore follow the radio's voice audio only.

## Squelch-break detection

Source: `airscriber/audio.py`, class `SquelchDetector`

The radio's own squelch silences its output between transmissions.
AirScriber watches for the level to rise clearly above that quiet floor.

### Noise floor

The first 1.5 seconds calibrate the floor $F$ as the 30th percentile of block levels.
A percentile ignores short bursts that happen during calibration.

After calibration, quiet blocks update the floor with an asymmetric exponential moving average.

$$F \leftarrow (1-\alpha)F + \alpha L, \qquad \alpha = \begin{cases} 0.2 & L < F \\ 0.01 & L \ge F \end{cases}$$

The floor falls fast and rises slowly.
A brief noise burst barely moves it.
A quieter room pulls it down within a second.

### Threshold

$$T = \max(F + \Delta_{open},\ L_{min})$$

The defaults are $\Delta_{open} = 12$ dB and $L_{min} = -55$ dBFS.
The absolute minimum stops a near-silent input from triggering on tiny fluctuations.

### Opening and closing

A transmission opens after `open_blocks` consecutive blocks with $L \ge T$.
The default of two blocks equals 100 ms.
The detector keeps a pre-roll ring buffer of 0.5 s.
The first syllable survives.

A transmission closes after `hang_s` of quiet blocks, 1.2 s by default.
Short pauses between words therefore stay inside one transmission.
The closing silence is trimmed back to a 0.3 s tail.

A clip is kept only with at least `min_segment_s` of loud blocks, 0.4 s by default.
A transmission longer than `max_segment_s` is split.
A signal that stays loud for that long is likely a stuck carrier.
The detector then raises the floor to $L - 3$ dB to recover.

## Resampling

Source: `airscriber/main.py`, `airscriber/audio.py`

Whisper expects 16 kHz mono audio.
Sound cards usually run at 44.1 or 48 kHz.
AirScriber resamples with a polyphase filter by the rational factor

$$\frac{\mathrm{up}}{\mathrm{down}} = \frac{16000/g}{f_s/g}, \qquad g = \gcd(16000, f_s).$$

For 44.1 kHz input that factor is 160/441.

## Storage format

Source: `airscriber/main.py`

Clips are stored as Ogg Opus at a variable bit rate of about 16 kbps.
One hour of continuous traffic needs about 7 MB.
Real logs use far less.
Even a busy frequency is silent most of the time.

## Transcription

Source: `airscriber/transcribe.py`

AirScriber uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper), a CTranslate2 build of OpenAI Whisper.

Decoding settings:

- language fixed to English
- beam search with width 5
- temperature fallback through 0.0, 0.2 and 0.4
- no conditioning on previous text, which prevents one clip's errors from leaking into the next
- a repetition penalty of 1.1

Silero voice activity detection runs first with a threshold of 0.4, 400 ms minimum silence and 300 ms speech padding.
The speech duration $S$ that remains after VAD feeds the acceptance tests.

### Clip-level confidence

Whisper returns segments, each with an average log probability $\ell_k$ and a no-speech probability $p_k$.
AirScriber weights them by segment duration $d_k$.

$$\bar{\ell} = \frac{\sum_k \ell_k d_k}{\sum_k d_k}, \qquad \bar{p} = \frac{\sum_k p_k d_k}{\sum_k d_k}$$

### Acceptance tests

A clip enters the log only after it passes every test in order.

| Test | Default limit | Catches |
|---|---|---|
| Speech after VAD $S$ | at least 0.3 s | Carriers and clicks |
| Transcript text | non-empty | Silence |
| No-speech probability $\bar{p}$ | at most 0.6 | Noise that Whisper doubts |
| Log probability $\bar{\ell}$ | at least −1.2 | Garbled guesses |
| Hallucination list | no match | Phrases like "Thanks for watching" |
| Prompt echo | at most 60% | Text copied from the prompt |
| Word rate | at least 0.4 words/s past 6 s | Long noise with a few invented words |

Whisper was trained on subtitled video.
It sometimes invents video phrases from pure noise.
The hallucination test strips known phrases and rejects the clip with fewer than two words left.

Prompt echo measures the share of transcript words inside any 4-word run copied from the prompt.

### Loop collapse

A decoder loop repeats a short unit, as in "two one two one two one".
A unit of one to four words repeated four or more times is cut back to two copies plus an ellipsis.

### Case normalization

The ATC model tends to write in capitals.
Words that are mostly capitals become lower case.
Known aviation acronyms, words with digits and the station's local names keep their form.

## Static removal

Source: `airscriber/denoise.py`

Static removal is off by default.
Benchmarks on synthetic static showed a small gain.
On real airband audio it changed transcripts in unpredictable ways.
The CLEAN playback button uses it for listening only.

### Spectral gating

AirScriber includes a port of the stationary mode of the `noisereduce` package.

1. Compute a short-time Fourier transform with 512-point frames and a 128-sample hop.
2. Convert magnitudes to decibels, floored 80 dB below each band's peak.
3. For each frequency band compute the threshold $\tau_f = \mu_f + 1.5\,\sigma_f$ over time.
4. Build a mask of 1 above the threshold and $1 - \delta$ below it, with $\delta = 0.6$ by default.
5. Smooth the mask with a triangular kernel about 500 Hz wide and 50 ms long.
6. Apply the mask and invert the transform.

### Declipping

Runs of samples at or above 0.97 of full scale are clipped peaks.
Each run up to 12 ms long is rebuilt with a cubic spline through six clean samples on each side.
The rebuilt peak keeps its sign and never shrinks below the clipped value.
The result is scaled to peak at 0.95.

## Callsign parsing

Source: `airscriber/callsign.py`

The parser turns spoken callsigns into standard forms.

- Phonetic letters map to letters, as in "charlie" to C.
- Spoken digits map to digits, including "niner", "tree" and "fife".
- Compound numbers expand, as in "fourteen eighty two" to 1482.
- Airline telephony names map to ICAO codes, as in "United" to UAL.

US tail numbers must fit the FAA N-number pattern.

```
N[1-9](\d{0,4} | \d{0,3}[A-HJ-NP-Z] | \d{0,2}[A-HJ-NP-Z]{2})
```

The letters I and O are excluded, as in the FAA registry.
A partial callsign such as "345CP" is kept as a suffix for matching.

## Aircraft matching

Source: `airscriber/flights.py`, function `score`

Each heard callsign is scored against every aircraft in the latest ADS-B snapshot.

| Condition | Points |
|---|---|
| Exact registration or flight number | 100 |
| Tail number matches after the N | 80 |
| Partial suffix of length $n$ | $65 + 2\min(n, 5)$ |
| Spoken aircraft type matches | +15 |
| Spoken aircraft type conflicts | −25 |
| Within 15 NM of the airport | +10 |
| 30 NM or more from the airport | −10 |
| Below 6000 ft or on the ground | +5 |
| Position older than 60 s | −15 |

The best aircraft scoring at least `match_threshold`, 70 by default, becomes the match.
Close alternatives are kept for display.

### Distance

Distances use the haversine great-circle formula with Earth radius $R = 3440.065$ NM.

$$d = 2R \arcsin\sqrt{\sin^2\frac{\Delta\varphi}{2} + \cos\varphi_1 \cos\varphi_2 \sin^2\frac{\Delta\lambda}{2}}$$

Here $\varphi$ is latitude and $\lambda$ is longitude in radians.

## ADS-B polling and backoff

Source: `airscriber/flights.py`

The tracker polls the first healthy source every 10 seconds.
A source that fails waits before its next try.
The wait honors a `Retry-After` header.
Without one the wait doubles from 30 s up to 15 minutes.

$$w_n = \min(30 \cdot 2^{\,n-1},\ 900)\ \mathrm{s}$$

OpenSky is tried only after every primary source is backing off, at most once per 240 s.
Positions older than 60 s are dropped.
The radar shows STALE after 45 s without fresh data and OFFLINE after 300 s.

## Conversation grouping

Source: `airscriber/conversations.py`

A new transmission joins the latest conversation under one condition.
Its start must fall within `gap_s` of that conversation's end.

$$t_{start} - t_{end}^{prev} \le g, \qquad g = 45\ \mathrm{s}$$

Otherwise it opens a new conversation.

## Trusted time

Source: `airscriber/clock.py`

AirScriber queries every configured NTP server.
It takes the median offset $\tilde{o}$ of the answers.

$$\tilde{o} = \mathrm{median}(o_1, \ldots, o_k)$$

The median resists one bad server.
The spread $\max(o) - \min(o)$ is shown as the sync accuracy.

The corrected time is then anchored to the monotonic clock.

$$t_{true}(m) = (t_{sys,0} + \tilde{o}) + (m - m_0)$$

Here $m$ is the monotonic reading.
Changes to the system clock between syncs cannot affect timestamps.
A resync runs every 10 minutes.
HTTPS `Date` headers serve as a fallback with one-second resolution.

## Model scoring

Source: `airscriber/asr_eval.py`

Corrections give a reference transcript for each corrected clip.
Both models are scored by word error rate.

$$\mathrm{WER} = \frac{S + D + I}{N}$$

$S$, $D$ and $I$ count substitutions, deletions and insertions in the word-level Levenshtein alignment.
$N$ is the number of reference words.

Text is normalized before comparison.
Digits become words, phonetic letters fold together and "niner" equals "nine".
A tail number such as N123AB therefore matches "November one two three alpha bravo".

Errors and reference words are summed across clips before dividing.
Long clips therefore count in proportion to their length.

AirScriber promotes the other model to primary under two conditions.
At least five clips must be scored for both models.
The other model's WER must also be at least 5 points lower.
The margin prevents flip-flopping between two similar models.

## Runway parsing

Source: `airscriber/enrich.py`, function `parse_runway`

The fallback parser reads the words after "runway".
Spoken digits and digits both work.
"Left", "center" and "right" become L, C and R.
A number outside 1 to 36 is rejected.
