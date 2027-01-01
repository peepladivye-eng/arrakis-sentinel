import { extraCopy } from '../../../config/copy/extra.en';
import { RescueDispatchPanel } from '../../../ui/panels/extra/rescue/RescuePanel';
import { connectRuntime } from '../../runtime';
import { mapRescueDispatchProps } from './mappers';

export function RescueAdapter() {
  connectRuntime.store.useStore((s) => s.clock.tick);
  const frame = connectRuntime.store.getFrame();
  const isMock = connectRuntime.isActiveTapeMock();
  const props = mapRescueDispatchProps(frame, isMock);

  return (
    <RescueDispatchPanel
      {...props}
      footerNote={props.footerNote ?? extraCopy.extra.rescueDispatch.autoDispatchNote}
    />
  );
}
