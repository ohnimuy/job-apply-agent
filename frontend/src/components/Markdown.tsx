import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

interface Props {
  text: string;
}

// 채팅 응답과 프로필 원장 텍스트 둘 다 Claude가 마크다운(##, **, -)으로 구조화해서
// 주는데, 렌더링 없이 그대로 보여주면 문법 기호가 날것으로 노출된다. 공통
// 컴포넌트로 묶어서 두 군데(ChatWindow, ProfilePanel)가 같은 스타일을 쓰게 한다.
export function Markdown({ text }: Props) {
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown>
    </div>
  );
}
