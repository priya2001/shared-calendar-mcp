import { NextRequest, NextResponse } from "next/server";
import { getServerSession } from "next-auth";
import { authOptions } from "@/lib/auth";

function getBackendHeaders(userEmail?: string | null): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (process.env.BACKEND_INTERNAL_API_KEY) {
    headers["X-API-Key"] = process.env.BACKEND_INTERNAL_API_KEY;
  }
  if (userEmail) {
    headers["X-User-Email"] = userEmail;
  }
  return headers;
}

export async function GET(req: NextRequest) {
  const backendUrl = process.env.BACKEND_API_URL;
  if (!backendUrl) {
    return NextResponse.json(
      { error: "BACKEND_API_URL is not configured" },
      { status: 500 }
    );
  }

  const session = await getServerSession(authOptions);
  const url = new URL(`${backendUrl.replace(/\/$/, "")}/events`);
  req.nextUrl.searchParams.forEach((value, key) => {
    url.searchParams.set(key, value);
  });

  const resp = await fetch(url.toString(), {
    headers: getBackendHeaders(session?.user?.email),
    cache: "no-store",
  });
  const data = await resp.json().catch(() => ({}));
  return NextResponse.json(data, { status: resp.status });
}

export async function POST(req: NextRequest) {
  const backendUrl = process.env.BACKEND_API_URL;
  if (!backendUrl) {
    return NextResponse.json(
      { error: "BACKEND_API_URL is not configured" },
      { status: 500 }
    );
  }

  const session = await getServerSession(authOptions);
  if (!session?.user?.email) {
    return NextResponse.json(
      { error: "UNAUTHORIZED", message: "Please sign in with Google to create events." },
      { status: 401 }
    );
  }

  const body = await req.json();
  const payload = {
    ...body,
    user_email: session.user.email,
    user_name: session.user.name || session.user.email.split("@")[0],
  };

  const resp = await fetch(`${backendUrl.replace(/\/$/, "")}/events`, {
    method: "POST",
    headers: getBackendHeaders(session.user.email),
    body: JSON.stringify(payload),
    cache: "no-store",
  });
  const data = await resp.json().catch(() => ({}));
  return NextResponse.json(data, { status: resp.status });
}
