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
  6. the contract's routes table names the stream;
  7. a cursor from before a restart (or evicted from the history) gets a schema-valid `resync`
     frame with its own id, and carries on from it;
  8. a journal row pushed by the log stream is one event, not one per reader, and an older row
     without the required fields is filled rather than dropped or published twice;
  9. private conversation words keep their owner's audience, a room stays open to its readers,
     and the stream delivers each to that audience only;
  10. an event published while a resync is sent still arrives after it.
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

    ("a cursor from before a restart gets no resync and stalls", FEED,
     "            if not self._history:\n                return [], cursor > self._seq\n"
     "            oldest = self._history[0][\"seq\"]\n"
     "            expired = cursor < oldest - 1 or cursor > self._seq\n",
     "            if not self._history:\n                return [], False\n"
     "            oldest = self._history[0][\"seq\"]\n"
     "            expired = cursor > 0 and cursor < oldest - 1\n"),

    ("a resync frame has no product and is not schema-valid", FEED,
     "                \"product\": product or ALL_PRODUCTS, \"data\": {}}\n",
     "                \"data\": {}}\n"),

    ("a resync from an empty journal repeats the next event's id", FEED,
     "        return {\"kind\": \"resync\", \"id\": str(self.latest()),\n",
     "        return {\"kind\": \"resync\", \"id\": str(max(1, self.latest())),\n"),

    ("a journal row the log stream pushed is published again by a card filter", FEED,
     "        if identity in self._log_seen:\n            return None\n",
     "        if False:\n            return None\n"),

    ("a plain journal line an older worker left is dropped", FEED,
     "            except ValueError:\n                parsed = None\n",
     "            except ValueError:\n                return None\n"),

    ("a plain journal line that reads as a JSON scalar is dropped", FEED,
     "            line = parsed if isinstance(parsed, dict) else {\"message\": line}\n",
     "            line = parsed if isinstance(parsed, dict) else (\n"
     "                None if parsed is not None else {\"message\": line})\n"),

    ("an old row missing its timestamp is published twice", FEED,
     "            data[\"ts\"] if isinstance(data.get(\"ts\"), str) and data[\"ts\"] else \"\",\n",
     "            datetime.now(UTC).isoformat(),\n"),

    ("an old journal row with an unknown kind is not filled", FEED,
     "        if data.get(\"kind\") not in EVENT_KINDS:\n            data[\"kind\"] = \"note\"\n",
     "        data.setdefault(\"kind\", \"note\")\n"),

    ("a private conversation names its senders but not its own audience", CHAT,
     "    only = (owner_of(sub.conversation)\n"
     "            if sub is not None and is_private(sub.conversation) else \"\")\n",
     "    only = sub.person if (sub is not None and sub.conversation != sub.project) else \"\"\n"),

    ("the stream matches a private audience by display id, not the conversation key", APP,
     "    conversation = getattr(actor, \"conversation\", \"\") or \"\"\n"
     "    person = owner_of(conversation) if is_private(conversation) else \"\"\n",
     "    person = actor.id or \"\"\n"),

    ("an event published while a resync is sent is skipped", APP,
     "                resync = feed.resync_frame(product)\n"
     "                seen = int(resync[\"id\"])\n"
     "                yield (f\"id: {resync['id']}\\ndata: "
     "{json.dumps(resync, sort_keys=True)}\\n\\n\")\n"
     "                sent = True\n",
     "                resync = feed.resync_frame(product)\n"
     "                yield (f\"id: {resync['id']}\\ndata: "
     "{json.dumps(resync, sort_keys=True)}\\n\\n\")\n"
     "                seen = feed.latest()\n"
     "                sent = True\n"),
]
