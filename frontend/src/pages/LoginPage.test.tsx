import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { LoginPage } from "./LoginPage";
import { GOOGLE_LOGIN_PATH, PASSWORD_LOGIN_PATH } from "../api/routes";

describe("LoginPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders email + password fields and a Google button", () => {
    render(<LoginPage />);
    expect(screen.getByLabelText(/email/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in with google/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^sign in$/i })).toBeInTheDocument();
  });

  it("fetches the OIDC start endpoint and navigates to its authorization_url", async () => {
    const assign = vi.fn();
    // window.location.assign is not implemented in jsdom — replace it.
    Object.defineProperty(window, "location", {
      value: { ...window.location, assign },
      writable: true,
    });
    const authorizationUrl = "https://accounts.google.com/o/oauth2/v2/auth?state=abc";
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ authorization_url: authorizationUrl, state: "abc" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const user = userEvent.setup();
    render(<LoginPage />);
    await user.click(screen.getByRole("button", { name: /sign in with google/i }));

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(GOOGLE_LOGIN_PATH, expect.any(Object)),
    );
    await waitFor(() => expect(assign).toHaveBeenCalledWith(authorizationUrl));
  });

  it("posts credentials to the password login endpoint on submit", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(null, { status: 200 }));
    const onSignedIn = vi.fn();

    const user = userEvent.setup();
    render(<LoginPage onSignedIn={onSignedIn} />);

    await user.type(screen.getByLabelText(/email/i), "op@store.com");
    await user.type(screen.getByLabelText(/password/i), "hunter2");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(PASSWORD_LOGIN_PATH, expect.any(Object)));
    const [, init] = fetchMock.mock.calls[0]!;
    expect(init).toMatchObject({ method: "POST" });
    expect(JSON.parse(String((init as RequestInit).body))).toEqual({
      email: "op@store.com",
      password: "hunter2",
    });
    await waitFor(() => expect(onSignedIn).toHaveBeenCalled());
  });

  it("shows an error and does not sign in when credentials are rejected", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Wrong password." }), { status: 401 }),
    );
    const onSignedIn = vi.fn();

    const user = userEvent.setup();
    render(<LoginPage onSignedIn={onSignedIn} />);

    await user.type(screen.getByLabelText(/email/i), "op@store.com");
    await user.type(screen.getByLabelText(/password/i), "nope");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/wrong password/i);
    expect(onSignedIn).not.toHaveBeenCalled();
  });
});
