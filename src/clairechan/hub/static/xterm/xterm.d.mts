// What the page uses of xterm.js 6.0.0

export class Terminal {
	constructor(options?: { cursorBlink?: boolean; fontSize?: number });
	readonly rows: number;
	readonly cols: number;
	loadAddon(addon: object): void;
	open(parent: HTMLElement): void;
	onData(listener: (data: string) => void): void;
	write(data: string): void;
	reset(): void;
	focus(): void;
	dispose(): void;
}
