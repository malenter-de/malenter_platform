// Generates /apple-touch-icon.png (180x180) from public/favicon.svg at build
// time with a solid white background so mobile home screens never place the
// circular mark on black.
import type { APIRoute } from "astro";
import sharp from "sharp";
import favicon from "../../public/favicon.svg?raw";

export const GET: APIRoute = async () => {
	const picture = await sharp(new TextEncoder().encode(favicon), { density: 400 })
		.resize(180, 180, { fit: "contain", background: "#ffffff" })
		.flatten({ background: "#ffffff" })
		.png()
		.toBuffer();
	return new Response(new Uint8Array(picture), {
		headers: { "Content-Type": "image/png" },
	});
};
