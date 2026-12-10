// Accessibility checks on shared components, rendered into jsdom with react-dom directly.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { ConfidenceBadge, Meter } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLElement | null = null;

function render(node: React.ReactNode): HTMLElement {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root!.render(node));
  return host;
}

afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
});

describe("Meter", () => {
  it("exposes its value to assistive technology", () => {
    const el = render(<Meter value={0.734} label="Route safety" />);
    const meter = el.querySelector('[role="meter"]')!;
    expect(meter.getAttribute("aria-label")).toBe("Route safety");
    expect(meter.getAttribute("aria-valuenow")).toBe("73");
    expect(meter.getAttribute("aria-valuemin")).toBe("0");
    expect(meter.getAttribute("aria-valuemax")).toBe("100");
  });
  it("clamps out-of-range values", () => {
    const el = render(<Meter value={1.7} label="x" />);
    expect(el.querySelector('[role="meter"]')!.getAttribute("aria-valuenow")).toBe("100");
  });
  it("shows the value as text, not colour alone", () => {
    const el = render(<Meter value={0.5} label="Confidence" />);
    expect(el.textContent).toContain("Confidence 50%");
  });
});

describe("ConfidenceBadge", () => {
  it("states the level in words alongside its colour", () => {
    const el = render(<ConfidenceBadge level="verified" score={0.91} />);
    expect(el.textContent).toBe("verified · 91%");
  });
});
