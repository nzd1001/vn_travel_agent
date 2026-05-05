import ReactMarkdown from 'react-markdown';

export default function ChatMessage({ message, isTyping = false }) {
  const isAssistant = message.role === 'assistant';

  return (
    <div className={`message message--${isAssistant ? 'assistant' : 'user'}`}>
      {isAssistant && (
        <span className="message__avatar" title="Hành Trình AI">✦</span>
      )}
      <div className="message__bubble">
        {isTyping ? (
          <div className="typing-dots">
            <span /><span /><span />
          </div>
        ) : isAssistant ? (
          <ReactMarkdown>{message.content}</ReactMarkdown>
        ) : (
          <p>{message.content}</p>
        )}
      </div>
    </div>
  );
}
