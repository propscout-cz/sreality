/* My board's Sharing block: the one ShareBlock, with a mode per share. A POST
 * answers both lists, so it lands in the cache as is.
 *
 * A chunk of its own (pages/Pipeline loads it when "Sdílení" opens): the block is
 * shown only on demand, so the first visit does not pay for it
 * (scripts/bundle-budget.mjs). */

import { useQueryClient } from '@tanstack/react-query';

import ShareBlock from '@/components/ShareBlock';
import { sharePipeline, unsharePipeline } from '@/lib/api';
import { revalidateTables } from '@/lib/curationSync';
import { pipelineShareKeys } from '@/lib/queries';
import type { PipelineShares } from '@/lib/types';

export default function PipelineSharing({ shares }: { shares: PipelineShares | null }) {
  const qc = useQueryClient();
  return (
    <ShareBlock
      title="Sdílení"
      lang="cs"
      modes
      description="Komu pipeline nasdílíte, uvidí jeho fáze a karty. S přístupem Úpravy může karty přesouvat a fáze spravovat, a na stránce nemovitosti upravovat jako vy štítky, kolekce, poznámky a odkaz. Odhady, hlídače, předvolby a vyúčtování zůstávají vaše."
      recipients={shares?.shared_with ?? []}
      onShare={(email, mode) =>
        sharePipeline(email, mode ?? 'read').then((next) => qc.setQueryData(pipelineShareKeys.all, next))
      }
      onRevoke={(account_id) =>
        unsharePipeline(account_id, 'shared_with').then(() => revalidateTables(qc, ['pipeline_shares']))
      }
    />
  );
}
