"""One typed, resumable event stream at /api/v1/events (#529), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/529_one_typed_resumable_event_stream.py

The claims, each a row:

  1. a fresh client starts at the next event, not at what the process already kept;
  2. a reconnect with the last id seen gets every event after it, none repeated and none lost;
  3. `product` and `card` narrow the stream, the card reference cleaned as actions clean it;
  4. a cursor or a card this stream did not give is a 400;
  5. every emitter of the four streams publishes every frame/yield it pushes to the feed: the
     floor socket, the product chat socket, the temporal stream and a run's log stream;
  6. the contract's routes table names the stream.
"""

TEST = "tests/test_a_client_follows_the_factory_through_one_event_stream.py"

APP = "beeverforge/api/app.py"
FEED = "beeverforge/api/event_feed.py"
CHAT = "beeverforge/api/product_chat.py"
CONTRACT = "docs/reference/the-front-end-api.md"

MUTATIONS = [
    ("a fresh client starts from the beginning of the journal", APP,
     "        seen = feed.latest() if start is None else start\n",
     "        seen = 0 if start is None else start\n"),

    ("a reconnect ignores the last id it saw", APP,
     "        seen = feed.latest() if start is None else start\n",
     "        seen = feed.latest()\n"),

    ("a reconnect receives the last event again", FEED,
     "            return [r for r in self._history if r[\"seq\"] > cursor], expired\n",
     "            return [r for r in self._history if r[\"seq\"] >= cursor], expired\n"),

    ("the product filter lets other products through", APP,
     "        if product and envelope.get(\"product\") != product:\n",
     "        if False:\n"),

    ("the card filter lets other cards through", APP,
     "        if card_ref and not _event_about_card(envelope, card_project, card_ref):\n",
     "        if False:\n"),

    ("the card filter's reference is not cleaned", APP,
     "        clean, problem = _clean_ref(card_ref)\n",
     "        clean, problem = card_ref.strip(), \"\"\n"),

    ("a cursor this stream did not give is accepted", APP,
     "        if not last_id.isdigit():\n",
     "        if False:\n"),

    ("the floor socket sends an update without publishing it", APP,
     "                event_feed.feed().publish_floor(changed_frame)\n",
     "                pass\n"),

    ("the temporal stream yields a jobs frame without publishing it", APP,
     "                event_feed.feed().publish_temporal(frame)\n",
     "                pass\n"),

    ("a run's log stream yields a line without publishing it", APP,
     "                    event_feed.feed().publish_log(project, issue, line)\n",
     "                    pass\n"),

    ("the product chat sends a frame without publishing it", CHAT,
     "            if generation is None or generation == state[\"generation\"]:\n"
     "                await ws.send_json(frame)\n"
     "                _published(frame)\n",
     "            if generation is None or generation == state[\"generation\"]:\n"
     "                await ws.send_json(frame)\n"
     "                pass\n"),

    ("the contract's routes table loses the events stream", CONTRACT,
     "| GET | `/api/v1/events` | floor | every event the four streams push today, as one typed, "
     "resumable stream (stream, section 4) |\n",
     ""),
]
