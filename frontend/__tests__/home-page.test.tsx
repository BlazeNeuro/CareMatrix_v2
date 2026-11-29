import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import HomePage from "@/app/page";

vi.mock("@/components/GradientASCII", () => ({
  default: () => <div data-testid="gradient-ascii" />,
}));

describe("HomePage", () => {
  it("renders rounded buttons and a responsive navbar with mobile menu toggle", () => {
    render(<HomePage />);

    const buttons = screen.getAllByRole("button");
    expect(buttons.length).toBeGreaterThanOrEqual(6);
    for (const button of buttons) {
      expect(button.className).toContain("rounded-full");
    }

    const desktopNav = screen.getByRole("navigation", { name: "Primary" });
    expect(desktopNav.className).toContain("hidden");
    expect(desktopNav.className).toContain("md:flex");

    const toggleButton = screen.getByRole("button", {
      name: "Open navigation menu",
    });
    expect(toggleButton).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByRole("navigation", { name: "Mobile navigation" })
    ).not.toBeInTheDocument();

    fireEvent.click(toggleButton);

    const mobileNav = screen.getByRole("navigation", {
      name: "Mobile navigation",
    });
    expect(mobileNav).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Close navigation menu" })
    ).toHaveAttribute("aria-expanded", "true");

    const mobileButtons = mobileNav.querySelectorAll("button");
    expect(mobileButtons).toHaveLength(4);
    for (const button of mobileButtons) {
      expect(button.className).toContain("rounded-full");
    }

    fireEvent.keyDown(window, { key: "Escape" });
    expect(
      screen.queryByRole("navigation", { name: "Mobile navigation" })
    ).not.toBeInTheDocument();
  });
});
