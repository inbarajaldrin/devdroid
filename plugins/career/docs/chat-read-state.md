# Shared chat read state

The workspace keeps one read cursor in `.private/chat-read.json` for all paired
web and phone clients. Fetching or polling messages never advances it. A visible,
open conversation acknowledges the agent replies it rendered. The cursor changes
no message, answer, application approval, notification delivery or submission
request.

All HTTP routes use the existing bearer token:

- `GET /chat` retains the plain message-list entrance.
- `GET /chat/page?since=N&known=TOKEN` returns `messages`, `last`, `thread_token`,
  `reset`, `read_through`, `read_revision`, `unread` and `read_target`.
- `POST /chat/read` accepts `{through, seen, by}` copied from the displayed
  `read_target`, with `by` identifying `web`, `phone` or `terminal-person`.

`since` is optional and defaults to zero. A client with a preceding page sends its
`last` and `thread_token` as `since` and `known`. Changed history or a replaced
thread returns `reset:true` and a complete message snapshot. Delivery metadata can
refresh without making unchanged agent text unread again.

`read_target` contains the highest observed agent message number and a token bound
to the agent-message content through that number. A later reply remains unread
when an older acknowledgement arrives. Changed text refuses the stale token;
older acknowledgements cannot move a valid cursor backwards. A read revision
allows clients to discard out-of-order cursor responses. Replaced conversation
content cannot inherit a cursor for different messages.

The web client reads the server cursor on every poll and acknowledges only while
the chat panel and document are visible. It keeps no persistent browser read
marker. The phone's WKWebView loads this same client and uses the same API.

Scripts use the same workflow entrance:

```python
view = workflow.chat_page()
workflow.dispatch('chat-read', **view['read_target'], by='terminal-person')
```

The CLI exposes `chat-page [--since N --known TOKEN]` and
`chat-read --through N --seen TOKEN`. Neither sends a message or starts an agent.
Malformed state or sequence numbers refuse rather than hiding unread replies.

Fixture checks cover content races, concurrent/late client acknowledgements,
authentication, a fresh client's storage and two isolated-origin live clients.
They exercise the existing layout; no screen layout is defined by this contract.
