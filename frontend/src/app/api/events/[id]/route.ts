import { NextRequest, NextResponse } from "next/server";
import { getServerSession } from "next-auth";
import { authOptions } from "@/lib/auth";

function getBackendHeaders(userEmail: string): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-User-Email": userEmail,
  };
  if (process.env.BACKEND_INTERNAL_API_KEY) {
    headers["X-API-Key"] = process.env.BACKEND_INTERNAL_API_KEY;
  }
  return headers;
}

export async function PATCH(
  req: NextRequest,
  context: { params: Promise<{ id: string }> }
) {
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
      { error: "UNAUTHORIZED", message: "Please sign in with Google to edit events." },
      { status: 401 }
    );
  }

  const { id } = await context.params;
  const body = await req.json();
  const payload = {
    ...body,
    user_email: session.user.email,
    user_name: session.user.name || session.user.email.split("@")[0],
  };

  const resp = await fetch(
    `${backendUrl.replace(/\/$/, "")}/events/${encodeURIComponent(id)}`,
    {
      method: "PATCH",
      headers: getBackendHeaders(session.user.email),
      body: JSON.stringify(payload),
      cache: "no-store",
    }
  );
  const data = await resp.json().catch(() => ({}));
  return NextResponse.json(data, { status: resp.status });
}

export async function DELETE(
  _req: NextRequest,
  context: { params: Promise<{ id: string }> }
) {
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
      { error: "UNAUTHORIZED", message: "Please sign in with Google to delete events." },
      { status: 401 }
    );
  }

  const { id } = await context.params;
  const resp = await fetch(
    `${backendUrl.replace(/\/$/, "")}/events/${encodeURIComponent(id)}?user_email=${encodeURIComponent(
      session.user.email
    )}`,
    {
      method: "DELETE",
      headers: getBackendHeaders(session.user.email),
      cache: "no-store",
    }
  );
  const data = await resp.json().catch(() => ({}));
  return NextResponse.json(data, { status: resp.status });
}
