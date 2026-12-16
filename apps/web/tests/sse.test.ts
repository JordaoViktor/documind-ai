import { describe, expect, it } from "vitest";

import { parseSseBuffer } from "@/lib/sse";

describe("parseSseBuffer", () => {
  it("parses events, ignores heartbeat comments and keeps partial tail", () => {
    const input =
      ": heartbeat\n\nevent: status\ndata: {\"stage\":\"retrieving\"}\n\nevent: final\ndata: {\"answer\":\"25 days\"}\n\n";
    const { events, rest } = parseSseBuffer(input);
    expect(events).toEqual([
      { event: "status", data: '{"stage":"retrieving"}' },
      { event: "final", data: '{"answer":"25 days"}' },
    ]);
    expect(rest).toBe("");

    const partial = parseSseBuffer(
      'event: status\ndata: {"stage":"retrieving"}\n\nevent: final\ndata: {"ans',
    );
    expect(partial.events).toHaveLength(1);
    expect(partial.rest).toBe('event: final\ndata: {"ans');
  });

  it("handles CRLF line endings", () => {
    const { events } = parseSseBuffer(
      'event: status\r\ndata: {"stage":"generating"}\r\n\r\n',
    );
    expect(events).toEqual([
      { event: "status", data: '{"stage":"generating"}' },
    ]);
  });
});
