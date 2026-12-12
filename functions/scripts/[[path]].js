// Keep the developer scripts in /scripts private on the live site.
// Pages publishes the whole repository, so this Function answers every
// /scripts/... request with the site's normal 404 page instead of the file.
export async function onRequest({ request, env }) {
  try {
    const page = await env.ASSETS.fetch(new URL('/404', request.url));
    if (page.ok) {
      return new Response(page.body, {
        status: 404,
        headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' },
      });
    }
  } catch (e) {}
  return new Response('Not found', { status: 404, headers: { 'Content-Type': 'text/plain' } });
}
