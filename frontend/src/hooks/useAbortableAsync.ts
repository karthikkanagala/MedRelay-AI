import { useEffect, useState } from "react";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";
import type { Facility, Medicine } from "../types";

export { getErrorMessage, isAbortError };

/** Load reference facility list once with AbortController cleanup. */
export function useFacilitiesAndMedicines(includeFacilities = true) {
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [medicines, setMedicines] = useState<Medicine[]>([]);
  const [lookupError, setLookupError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const tasks: Array<Promise<unknown>> = [
      includeFacilities
        ? apiFetch<Facility[]>("/api/facilities", { signal: controller.signal })
        : Promise.resolve([] as Facility[]),
      apiFetch<Medicine[]>("/api/medicines", { signal: controller.signal }),
    ];
    Promise.all(tasks)
      .then(([facs, meds]) => {
        if (controller.signal.aborted) return;
        if (includeFacilities) setFacilities(facs as Facility[]);
        setMedicines(meds as Medicine[]);
        setLookupError(null);
      })
      .catch((err) => {
        if (!isAbortError(err)) {
          setLookupError(getErrorMessage(err, "Unable to load reference catalog"));
        }
      });
    return () => controller.abort();
  }, [includeFacilities]);

  return { facilities, medicines, lookupError };
}
