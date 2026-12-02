import { describe, expect, it } from "vitest";
import { intentOf, wasCancelled } from "./auth";

describe("intentOf", () => {
  it("is a sign-up for ?signup or ?screen_hint=signup, else a sign-in", () => {
    expect(intentOf("")).toBe("sign_in");
    expect(intentOf("?signup")).toBe("sign_up");
    expect(intentOf("?screen_hint=signup")).toBe("sign_up");
    expect(intentOf("?screen_hint=login")).toBe("sign_in");
  });
});

describe("wasCancelled", () => {
  it("reads the OAuth error code, not the message Auth0's description fills", () => {
    // oidc-client-ts's ErrorResponse: `error` is the code, the message its description.
    const answer = (error: string, description: string) => Object.assign(new Error(description), { name: "ErrorResponse", error });
    expect(wasCancelled(answer("access_denied", "The user cancelled"))).toBe(true);
    expect(wasCancelled(answer("access_denied", ""))).toBe(true);
    expect(wasCancelled(answer("server_error", "access_denied somewhere in the text"))).toBe(false);
    expect(wasCancelled(new Error("access_denied"))).toBe(false);
    expect(wasCancelled("access_denied")).toBe(false);
    expect(wasCancelled(null)).toBe(false);
  });
});
