import { TodoBadge } from '../app/TodoBadge'
import { getChatExample } from '../data'
import { useFeatureData } from '../data/useFeatureData'

/** The chat panel layout: message list, input and send, all inert until a chat backend exists. */
export function ChatPanel() {
  const { result } = useFeatureData(getChatExample)
  const messages = result?.data ?? []
  return (
    <section className="console-col" aria-labelledby="console-chat-title">
      <h3 id="console-chat-title">Chat</h3>
      <TodoBadge needs="LLM provider and hub MCP" id="console-chat" />
      {result !== null && messages.length === 0 && (
        <p className="console-note">No conversation yet.</p>
      )}
      {messages.length > 0 && <p className="console-note">Example conversation</p>}
      <ul className="console-chat-list" aria-label="Chat messages">
        {messages.map((message, index) => (
          <li key={index} className="console-chat-message" data-from={message.from}>
            <span className="console-chat-from">{message.from === 'user' ? 'You' : 'Assistant'}</span>{' '}
            {message.text}
          </li>
        ))}
      </ul>
      <label htmlFor="console-chat-input">Message</label>
      <input id="console-chat-input" type="text" disabled />
      <button type="button" disabled>
        Send
      </button>
    </section>
  )
}
