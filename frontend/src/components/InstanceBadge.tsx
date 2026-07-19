import { instanceAddress, isTestInstance, type InstanceIdentity } from "../api/health";
import "./InstanceBadge.css";

interface Props {
  instance: InstanceIdentity | null;
}

/**
 * The spec 07 §3 instance-identity surface. Two duties, on every page:
 *  1. Always show which instance this is — its address (host:port) — so a human never
 *     confuses the test copy with production (§3, and the §6 "check the address" caution).
 *  2. On the test instance, carry a visible badge: a coral outline chip (design 03 §1, the
 *     test-instance badge token; component inventory §1 "Test-instance badge").
 */
export function InstanceBadge({ instance }: Props) {
  if (!instance) {
    return (
      <div className="instance-identity" data-loading="true">
        <span className="instance-address">connecting…</span>
      </div>
    );
  }

  const isTest = isTestInstance(instance);
  return (
    <div className="instance-identity">
      {isTest && (
        <span className="test-badge" role="status" aria-label="Test instance">
          TEST INSTANCE
        </span>
      )}
      <span
        className="instance-address"
        title={`data dir: ${instance.data_dir}`}
        aria-label={`This instance runs at ${instanceAddress(instance)}`}
      >
        {instanceAddress(instance)}
      </span>
    </div>
  );
}
