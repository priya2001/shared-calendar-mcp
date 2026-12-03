import type { NextAuthOptions } from "next-auth";
import GoogleProvider from "next-auth/providers/google";

const GOOGLE_SCOPES = [
  "openid",
  "email",
  "profile",
  "https://www.googleapis.com/auth/calendar.events",
  "https://www.googleapis.com/auth/calendar.readonly",
].join(" ");

async function syncUserToBackend(params: {
  email: string;
  name: string;
  picture: string;
  access_token: string;
  refresh_token?: string;
  expires_at?: number;
}) {
  const backendUrl = process.env.BACKEND_API_URL;
  if (!backendUrl) return;

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (process.env.BACKEND_INTERNAL_API_KEY) {
    headers["X-API-Key"] = process.env.BACKEND_INTERNAL_API_KEY;
  }

  try {
    await fetch(`${backendUrl.replace(/\/$/, "")}/auth/sync-user`, {
      method: "POST",
      headers,
      body: JSON.stringify(params),
      cache: "no-store",
    });
  } catch (err) {
    console.error("Failed to sync OAuth user to backend:", err);
  }
}

export const authOptions: NextAuthOptions = {
  providers: [
    GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID ?? "",
      clientSecret: process.env.GOOGLE_CLIENT_SECRET ?? "",
      authorization: {
        params: {
          scope: GOOGLE_SCOPES,
          access_type: "offline",
          prompt: "consent",
        },
      },
    }),
  ],
  session: {
    strategy: "jwt",
  },
  callbacks: {
    async signIn({ user, account }) {
      if (user?.email && account) {
        await syncUserToBackend({
          email: user.email,
          name: user.name ?? "",
          picture: user.image ?? "",
          access_token: account.access_token ?? "",
          refresh_token: account.refresh_token,
          expires_at: account.expires_at,
        });
      }
      return true;
    },
    async jwt({ token, user, account }) {
      if (user) {
        token.email = user.email;
        token.name = user.name;
        token.picture = user.image;
      }
      if (account?.access_token) {
        token.hasGoogleCalendarScope = true;
      }
      return token;
    },
    async session({ session, token }) {
      if (session.user) {
        session.user.email = token.email as string;
        session.user.name = (token.name as string) || "";
        session.user.image = (token.picture as string) || "";
      }
      return session;
    },
  },
  secret: process.env.NEXTAUTH_SECRET,
};
