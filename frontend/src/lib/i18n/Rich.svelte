<script lang="ts">
  import type { Snippet } from 'svelte';

  /** A sentence with markup in it, whole for the translator:
   *
   *    <Rich text={t('Up {amount} since {day}.')} {day}>
   *      {#snippet amount()}<b>{money}</b>{/snippet}
   *    </Rich>
   *
   *  Each {name} shows the snippet, or else the plain value, of that name. */
  type Props = { text: string } & Record<string, Snippet | string | number>;
  let { text, ...parts }: Props = $props();

  // odd items are the names
  const pieces = $derived(text.split(/\{(\w+)\}/));
</script>

{#each pieces as piece, i (i)}{#if i % 2 === 0}{piece}{:else if typeof parts[piece] === 'function'}{@render parts[piece]()}{:else}{parts[piece] ?? `{${piece}}`}{/if}{/each}
