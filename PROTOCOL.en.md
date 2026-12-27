# nabd protocol

English translation of the [French protocol document](PROTOCOL.md).

- [Introduction](#introduction)
- [Examples](#examples)
  - [Interactive console](#interactive-console)
  - [Sending a set of commands](#sending-a-set-of-commands)
- [Packets `state`](#packets-state)
- [Packets `info`](#packets-info)
- [Packets `ears`](#packets-ears)
- [Packets `command`](#packets-command)
- [Packets `message`](#packets-message)
- [Packets `cancel`](#packets-cancel)
- [Packets `wakeup`](#packets-wakeup)
- [Packets `sleep`](#packets-sleep)
- [Packets `mode`](#packets-mode)
- [Packets `asr_event`](#packets-asr_event)
- [Packets `ears_event`](#packets-ears_event)
- [Packets `button_event`](#packets-button_event)
- [Packets `rfid_event`](#packets-rfid_event)
- [Packets `response`](#packets-response)
- [Packets `rfid_write`](#packets-rfid_write)
- [Packets `microphone`](#packets-microphone)
- [Packets `gestalt`, `test`, `config-update`, and `shutdown`](#packets-gestalt-test-config-update-and-shutdown)

## Packets `microphone`

The local System page uses this packet for microphone diagnostics on supported
sound cards. `{"type":"microphone","action":"status","request_id":"1"}`
returns `status`, the capture `gain` (0–100), and a `test` object containing
`state`, `level`, `peak`, and `error`. `level` is a logarithmic 0–100 input
meter; `peak` is the maximum linear percentage of full scale during the test.

`action: "gain"` with an integer `gain` from 0 to 100 changes and saves the
capture gain. `action: "start"` starts an approximately five-second recording
when the rabbit is idle. Poll `status` while the test changes from `starting`
to `recording`, `playing`, and then `complete` or `error`. Playback is on the
rabbit, the audio is held in memory only, and the test stops automatically.
An unavailable microphone, busy rabbit, or invalid request returns an error.

## Introduction

nabd is a TCP/IP server that provides an interface for service daemons. It listens on port 10543.
Each packet is a line (CRLF) encoded as JSON. Every packet has a `"type"` field.

## Examples

To interact with the rabbit by sending it packets, you must enable SSH so that you can connect to it on the command line. For security reasons, traffic on the protocol port is restricted to 127.0.0.1/localhost: access is only available locally on the rabbit.

### Interactive console

Once connected to the rabbit, run the following command to see its status and send it a command by typing it (press Enter to submit):
```
 nc -4 -v localhost 10543
```

Press Ctrl+C to exit the `nc` utility.

### Sending a set of commands

To prepare a set of actions in advance (for example, to send a notification, play a choreography, or just have fun), create a text file with one command per line:
```
 {"type":"ears", "left": 10, "right": 15}
 {"type":"ears", "left": 5, "right": 0}
```

You can then send this file of packets to the nabd process:
```
cat my_commands.json | nc -4 -w 5 -v localhost 10543
```

## Packets `state`

Indicates the rabbit's state. This packet is sent when a connection is established and whenever the state changes.

Sender: nabd

- `{"type":"state","state":state}`

The `"state"` field can be:
- `"asleep"`: the rabbit is asleep;
- `"idle"`: the rabbit is awake and displaying information;
- `"interactive"`: the rabbit is in interactive mode;
- `"playing"`: the rabbit is playing a command.

## Packets `info`

Changes the rabbit's visual animation, that is, what it displays while idle (mode `"idle"`).

Senders: services

- `{"type":"info","request_id":request_id,"info_id":info_id,"animation":animation}`

The `"request_id"` field is optional and is returned in the response.

The required `"info_id"` field identifies the info item to change. It is a string.

The optional `"animation"` field specifies the visual animation. If it is absent, the info item is removed. If present, it is an object:

`{"tempo":tempo, "colors":colors}`

`tempo` is in milliseconds.
`colors` is a list of LED colors:

`{"left":color,"center":color,"right":color}`

All fields are optional (`{}` means all LEDs are off).
`color` can be:
- a number from 0 to 15 representing a value in the original palette (0 = black, 15 = orange);
- a string representing a color in HTML format (`#` followed by 3 bytes in hexadecimal) or by name.

## Packets `ears`

Changes the ear positions while idle (mode `"idle"`). Ear positions in interactive mode can be changed with a `"command"` packet using a choreography. The `"ears"` packet is intended for the ear-pairing service.

Senders: services

- `{"type":"ears","request_id":request_id,"left":left_ear,"right":right_ear,"event":boolean}`

The `"request_id"` field is optional and is returned in the response.

The `"left"` and `"right"` fields are optional (at least one is required). `left_ear` and `right_ear` are integers representing the ear positions.

The `"event"` field is optional. It can be used to stimulate the local ear-pairing service by sending this packet to the rabbit without manually moving its ears. If `"event"` is `true`, nabd simulates an `ears_event` packet with the new ear positions.

## Packets `command`

Command for the rabbit to execute.

Senders: services

- `{"type":"command","request_id":request_id,"sequence":sequence,"expiration":expiration_date,"cancelable":cancelable}`

The `"request_id"` field is optional and is returned in the response.

The `"expiration"` field is optional and specifies when the command expires. The command is played when the rabbit is available (not asleep or busy) and the expiration time has not passed.

The required `"sequence"` field is a list of elements of this type:

`{"audio":audio_list,"choreography":choreography}`

The `"audio"` and `"choreography"` fields are optional.

`audio_list` is a list of sounds to play. Each sound can be:

- a list of resources separated by semicolons (`;`).

Each resource is a path to a sound, such as `"nabmastodon/communion.wav"`. The lookup first checks the subdirectory for the rabbit's current language in each application (for example, `"sounds/fr_FR"`), then the `"sounds"` directory. Applications are checked in the order listed in `"settings.py"`. The first sound found is played.

If a resource ends in `"*"` or `"*.suffix"`, a sound is chosen at random from the matching files found in those directories.

`choreography` can be:
- a list of choreography resource paths, looked up in the `choreographies` directories of the applications using the same mechanism as for sounds;
- `"urn:x-chor:streaming"` for a streaming choreography with a random palette;
- `"urn:x-chor:streaming:N"` for a streaming choreography with palette N;
- `"data:application/x-nabaztag-mtl-choreography;base64,<BASE64>"` for a choreography supplied in Base64.

The choreography plays while the audio files in the list are playing and is stopped when the audio ends.
If no sound is played, the choreography plays to completion.
If the same choreography is specified for successive sequence items, it is not interrupted.

The `"cancelable"` field is optional. By default, a button click cancels the command. If `cancelable` is `false`, the button does not cancel the command (the service must handle the button itself).

Commands with audio are normally coordinated with Warren before playback. The optional `"warren_bypass":true` field reserves immediate playback for interactions (for example, a radio), which may overlap with other rabbits. Commands in interactive mode are played immediately.

## Packets `message`

Messages to be spoken by the rabbit.

Senders: services

- `{"type":"message","request_id":request_id,"signature":signature,"body":body,"cancelable":cancelable}`

The `"request_id"` field is optional and is returned in the response.

The `"expiration"` field is optional and specifies when the command expires. The command is played when the rabbit is available (not asleep or busy) and the expiration time has not passed.

The `"signature"` field is optional and has this form:

`{"audio":audio_list,"choreography":choreography}`

The required `"body"` field is a list of elements of this type:

`{"audio":audio_list,"choreography":choreography}`

The `"audio"` and `"choreography"` fields are optional.

`audio_list` is a list of sounds to play, as for `"command"` packets.
`choreography` is a choreography, as for `"command"` packets. However, if it is not specified, the streaming choreography is used.

The signature is played first, followed by the message body, then the signature is played again.

The `"cancelable"` field is optional. By default, a button click cancels the command. If `cancelable` is `false`, the button does not cancel the command (the service must handle the button itself).

Messages with audio are normally coordinated with Warren.
`"warren_bypass":true` allows immediate interactive playback.
`"warren_event"` is reserved for scheduled hourly announcements: it contains the Unix UTC minute of the event and allows Warren to choose a single rabbit. An announcement that is not selected receives a `canceled` response. If Warren is unavailable, local playback continues and sounds may overlap.

## Packets `cancel`

Cancels a command that is currently running or scheduled.

Senders: services

- `{"type":"cancel","request_id":request_id}`

The required `"request_id"` field must match the `"request_id"` of the command to cancel. This works only for commands, messages, and `rfid_write` packets; it does not work for other packet types.

## Packets `wakeup`

Wakes up the rabbit.

Senders: services

- `{"type":"wakeup","request_id":request_id}`

The `"request_id"` field is optional and is returned in the response.

## Packets `sleep`

Puts the rabbit to sleep. The rabbit goes to sleep once all commands have finished and it is in `"idle"` mode.

Senders: services

- `{"type":"sleep","request_id":request_id}`

The `"request_id"` field is optional and is returned in the response.

## Packets `mode`

Senders: services

Changes the mode for a service.

- `{"type":"mode","request_id":request_id,"mode":mode,"events":events}`

The `"mode"` field can be:
- `"idle"`
- `"interactive"`

The optional `"events"` field is a list containing:
- `"asr/*"`
- `"button"`
- `"ears"`
- `"rfid/*"`

In `"idle"` mode, if `"events"` is not specified, it is equivalent to an empty list: the service receives no events. If `"asr/*"`, `"button"`, `"ears"`, or `"rfid/*"` are specified, the service receives the corresponding events while the rabbit is awake and is not in interactive mode with another service. By default, the mode is `"idle"` with no events.

In `"interactive"` mode, the service takes control of the rabbit and receives the specified events. The rabbit stops displaying info. Only one service can be in interactive mode at a time. If `"events"` is not specified, the service receives all events. Other services do not receive events, the rabbit does not play commands, and it does not go to sleep. Interactive mode ends when the service sends a `"mode"` packet with mode `"idle"` (or when the connection is closed).

## Packets `asr_event`

Sender: nabd

Notifies services that a voice command has been recognized.
The `"nlu"` field contains details of the recognized command from the NLU engine.
In particular, the `"intent"` field contains the detected intent.

`{'type': 'asr_event', 'nlu': {'intent': intent}}`

## Packets `ears_event`

Sender: nabd

Notifies services that the ears have moved.
In `"idle"` mode, nabd detects the ear positions and sends them to services (for the ear-pairing service).
The packet then has this form:
- `{"type":"ears_event","left":ear_left,"right":ear_right}`

In `"interactive"` mode, nabd reports which ear moved.

The packet then has this form:
- `{"type":"ears_event","ear": ear}`

## Packets `button_event`

Sender: nabd

Notifies services that the button was pressed. It is sent to services that request this event type (in `"idle"` or `"interactive"` mode).

- `{"type":"button_event","event":event}`

The `"event"` field can be:
- `"down"`
- `"up"`
- `"click"`
- `"double_click"`
- `"click_and_hold"`

## Packets `rfid_event`

Sender: nabd

Notifies services that an NFC tag was detected or removed. It is sent to services that request this event type (in `"idle"` or `"interactive"` mode).

- `{"type":"rfid_event", "tech":tech, "uid":uid, "event":event}`

The `"event"` field can be:
- `"detected"`
- `"removed"`

When `"detected"`, the packet contains additional `"support"` and `"tag_info"` fields describing the tag.

The `"support"` field can be:
- `"formatted"`
- `"foreign-data"`
- `"locked"`
- `"empty"`
- `"unknown"`

If `"formatted"`, the packet contains additional `"picture"`, `"app"`, and `"data"` fields describing the tag's contents.

For a Karotz tag (flatnanoz, nano:ztag, bookz, etc.) or a Violet tag rewritten in Karotz format, `"tag_info"` contains a `"karotz"` field decoded from block 7: `{"app":app, "type":type, "pict":pict, "color":color}`. `"type"` can be `"flat"`, `"nanoztag"`, `"ztamps"`, `"dress"`, or `"bookz"`. For bookz tags, `"pict"` is the tag's position in the book. `"color"` can be `"none"`, `"red"`, `"blue"`, `"green"`, `"yellow"`, `"pink"`, `"black"`, `"grey"`, `"orange"`, `"purple"`, `"white"`, `"dark_red"`, `"dark_blue"`, `"dark_green"`, `"dark_yellow"`, or `"brown"`. pynab preserves block 7 and writes its data starting at block 8, so `"data"` is limited to 28 bytes instead of 32. The same applies to tags whose block 7 is locked.

## Packets `response`

Sender: nabd

Response from nabd to a packet sent by a service.

- `{"type":"response","request_id":request_id,"status":"ok"}`
- `{"type":"response","request_id":request_id,"status":"canceled"}`
- `{"type":"response","request_id":request_id,"status":"expired"}`
- `{"type":"response","request_id":request_id,"status":"error","class":class,"message":message}`

The `"ok"` status means that the info was added, the command was executed, or the mode was changed. For a command, this response is sent when the command has finished. The same applies to a `"sleep"` packet. If present, `"request_id"` contains the ID provided in the request.

The `"canceled"` status means that the user canceled the command with the button.

The `"expired"` status means that the command has expired.

The `"error"` status indicates a protocol error. `class` and `message` are strings.

## Packets `rfid_write`

Used internally to configure RFID tags.

- `{"type":"rfid_write","request_id":request_id,"tech":tech,"uid":uid,"picture":picture,"app":app,"data":data,"timeout":timeout}`
- `{"type":"rfid_write","request_id":request_id,"tech":tech,"uid":uid,"clear":true,"timeout":timeout}`

With `"clear":true`, nabd erases pynab's data from the tag instead of writing it (`"picture"`, `"app"`, and `"data"` are then unnecessary). Only `"st25tb"` tags read since nabd started can be erased: reading the tag identifies where pynab's data begins. Block 7 of a Karotz tag is preserved.

A `cancel` packet with the same `"request_id"`, sent by the same service, stops waiting for the tag. The response is then `{"type":"response","request_id":request_id,"status":"canceled"}`.

## Packets `gestalt`, `test`, `config-update`, and `shutdown`

Used internally for communication between the website and nabd.
