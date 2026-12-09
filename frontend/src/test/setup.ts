import "@testing-library/jest-dom";
import { TextDecoder, TextEncoder } from "node:util";

// React Router 7 uses TextEncoder, which jsdom doesn't provide.
Object.assign(globalThis, { TextEncoder, TextDecoder });
