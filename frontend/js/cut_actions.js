export function buildCutBody(cut, sessionCode, streamId) {
  const base = { session_code: sessionCode, stream_id: streamId || "demo-stream" };
  if (cut === 10 || cut === 15) {
    if (cut === 15) {
      return {};
    }
    return { session_code: sessionCode };
  }
  if (cut === 12 || cut === 13) {
    return base;
  }
  if (cut === 14) {
    return { session_code: sessionCode, last_block: 3 };
  }
  if (cut === 2) {
    return { session_code: sessionCode, hex_body: "42414430" };
  }
  if (cut === 1) {
    // SMP-LEN-GT-01：TLV 声明长度 256，标签后仅剩 2 字节，触发切口 1 执法
    return { session_code: sessionCode, hex_body: "4246303201000100000100cafe" };
  }
  return { session_code: sessionCode, hex_body: "424630320100" };
}