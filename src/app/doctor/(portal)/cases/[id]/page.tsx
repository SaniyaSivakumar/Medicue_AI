"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useParams } from "next/navigation";
import React, { Suspense, useEffect, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { BackButton } from "@/components/layout";
import { XrayViewer } from "@/components/patient";
import {
  Select,
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  Modal,
  Spinner,
  Textarea,
} from "@/components/ui";
import { ROUTES } from "@/lib/navigation/routes";
import {
  useDoctorCaseDetail,
  useDoctorScanAnalysis,
  useRequestDoctorGradCam,
  useUpdateCaseStatus,
  type DoctorGradCamHeatmapResponse,
} from "@/lib/queries/useDoctorPortal";
import {
  doctorReportSchema,
  type DoctorReportInput,
} from "@/lib/schemas/doctor";

function DoctorCaseDetailContent() {
  const params = useParams<{ id: string }>();
  const caseId = params?.id ?? "";

  const {
    data: caseDetail,
    isLoading,
    isError,
    error,
    refetch,
  } = useDoctorCaseDetail(caseId);

  const actionMutation = useUpdateCaseStatus();
  const gradCamMutation = useRequestDoctorGradCam();
  const [confirmAction, setConfirmAction] = useState<
    "approve_and_sign" | "reject" | null
  >(null);
  const [selectedPathology, setSelectedPathology] = useState<string>("");
  const [gradCamCache, setGradCamCache] = useState<
    Record<string, DoctorGradCamHeatmapResponse & { version: number }>
  >({});
  const [showHeatmapOverlay, setShowHeatmapOverlay] = useState(false);

  const caseScanId = caseDetail?.scanId ?? "";
  const { data: scanAnalysis } = useDoctorScanAnalysis(caseScanId);

  const pathologyOptions = useMemo(() => {
    const scores = scanAnalysis?.confidenceValues;
    if (!scores) return [];
    return Object.entries(scores)
      .filter(([, score]) => typeof score === "number" && Number.isFinite(score))
      .sort((a, b) => b[1] - a[1])
      .map(([label, score]) => ({
        value: label,
        label: `${label} (${(score * 100).toFixed(1)}%)`,
      }));
  }, [scanAnalysis?.confidenceValues]);

  const defaultPathology = useMemo(() => {
    if (
      scanAnalysis?.predictedClass &&
      pathologyOptions.some((opt) => opt.value === scanAnalysis.predictedClass)
    ) {
      return scanAnalysis.predictedClass;
    }
    return pathologyOptions[0]?.value ?? "";
  }, [scanAnalysis?.predictedClass, pathologyOptions]);

  const effectivePathology =
    selectedPathology &&
    pathologyOptions.some((opt) => opt.value === selectedPathology)
      ? selectedPathology
      : defaultPathology;

  const activeCacheKey =
    caseScanId && effectivePathology
      ? `${caseScanId}:${effectivePathology}`
      : "";
  const activeGradCam = activeCacheKey ? gradCamCache[activeCacheKey] : undefined;

  const effectiveHeatmapUrl = useMemo(() => {
    if (activeGradCam) {
      const separator = activeGradCam.heatmapUrl.includes("?") ? "&" : "?";
      return `${activeGradCam.heatmapUrl}${separator}v=${activeGradCam.version}`;
    }
    if (effectivePathology && effectivePathology === defaultPathology) {
      return scanAnalysis?.heatmapUrl ?? caseDetail?.heatmapUrl ?? undefined;
    }
    return undefined;
  }, [
    activeGradCam,
    caseDetail?.heatmapUrl,
    defaultPathology,
    effectivePathology,
    scanAnalysis?.heatmapUrl,
  ]);

  const onGenerateGradCam = () => {
    if (!caseScanId || !effectivePathology) return;
    gradCamMutation.reset();
    gradCamMutation.mutate(
      { scanId: caseScanId, pathology: effectivePathology },
      {
        onSuccess: (result) => {
          const cacheKey = `${result.scanId}:${result.pathology}`;
          setGradCamCache((prev) => ({
            ...prev,
            [cacheKey]: { ...result, version: Date.now() },
          }));
          setShowHeatmapOverlay(true);
        },
      },
    );
  };

  const {
    register,
    handleSubmit,
    reset,
    trigger,
    watch,
    formState: { errors },
  } = useForm<DoctorReportInput>({
    resolver: zodResolver(doctorReportSchema),
    defaultValues: {
      findings: "",
      observations: "",
      doctorNotes: "",
      signaturePinOrPassphrase: "",
    },
  });

  useEffect(() => {
    if (!caseDetail) return;
    reset((prev) => ({
      ...prev,
      findings: caseDetail.doctorFindings ?? "",
      observations: caseDetail.doctorObservations ?? "",
      doctorNotes: caseDetail.doctorNotes ?? "",
      signaturePinOrPassphrase: "",
    }));
  }, [caseDetail, reset]);

  const handleSaveDraftOrRequestInfo = async (
    action: "save_draft" | "request_info",
  ) => {
    const valid = await trigger(["findings", "observations"]);
    if (!valid) return;
    const values = watch();
    actionMutation.reset();
    actionMutation.mutate({
      caseId,
      status:
        action === "save_draft"
          ? (caseDetail?.status ?? "pending_review")
          : "needs_info",
      findings: values.findings,
      observations: values.observations,
      doctorNotes: values.doctorNotes,
    });
  };

  const handleOpenConfirm = (action: "approve_and_sign" | "reject") => {
    handleSubmit(() => {
      setConfirmAction(action);
    })();
  };

  const executeConfirmedAction = () => {
    if (!confirmAction) return;
    actionMutation.reset();
    const values = watch();
    actionMutation.mutate({
      caseId,
      status:
        confirmAction === "approve_and_sign" ? "verified" : "rejected",
      findings: values.findings,
      observations: values.observations,
      doctorNotes: values.doctorNotes,
      signaturePinOrPassphrase: values.signaturePinOrPassphrase,
    });
    setConfirmAction(null);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <BackButton
          label="Back to Pending Cases"
          fallbackHref={ROUTES.doctor.pendingCases}
        />
        <Badge variant="info">Case #{caseId || "N/A"}</Badge>
      </div>

      {isLoading ? (
        <Card>
          <CardContent className="py-12 flex items-center justify-center gap-2 text-medical-blue">
            <Spinner size="md" label="Loading case details" />
            <span className="font-sans text-sm text-charcoal">
              Loading patient case...
            </span>
          </CardContent>
        </Card>
      ) : isError ? (
        <Alert
          variant="alert"
          title="Unable to Load Case"
          action={
            <Button variant="danger" size="sm" onClick={() => refetch()}>
              Retry
            </Button>
          }
        >
          {error.message}
        </Alert>
      ) : !caseDetail ? (
        <Card>
          <CardHeader>
            <CardTitle>Patient Case Unavailable</CardTitle>
            <CardDescription>
              Requested Case ID: {caseId || "Unspecified"}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <EmptyState
              title="No Case Data Returned"
              description="This case could not be retrieved. It may have been removed or is no longer assigned to you."
              action={
                <Link href={ROUTES.doctor.pendingCases}>
                  <Button variant="primary">Return to Pending Cases</Button>
                </Link>
              }
            />
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-6">
          {/* Case Header Summary */}
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-medical text-xs uppercase tracking-wider text-medical-blue mb-1">
                    Patient: {caseDetail.patientName} ({caseDetail.patientId})
                  </p>
                  <CardTitle className="text-xl">
                    {caseDetail.scanTitle}
                  </CardTitle>
                  <CardDescription>
                    Submitted: {caseDetail.submittedAt}
                    {caseDetail.patientNote
                      ? ` · Patient Note: "${caseDetail.patientNote}"`
                      : ""}
                  </CardDescription>
                </div>
                <Badge
                  variant={
                    caseDetail.status === "verified" ? "solid-primary" : "info"
                  }
                >
                  {caseDetail.status === "verified"
                    ? "Doctor Verified"
                    : caseDetail.status.replace("_", " ")}
                </Badge>
              </div>
            </CardHeader>
          </Card>

          <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
            {/* Left: X-ray Viewer + AI Preliminary Findings */}
            <div className="xl:col-span-7 space-y-6">
              <XrayViewer
                title={`CASE #${caseDetail.id} · ${caseDetail.scanTitle}`}
                imageUrl={caseDetail.imageUrl}
                heatmapUrl={effectiveHeatmapUrl}
                showHeatmap={showHeatmapOverlay}
                onShowHeatmapChange={setShowHeatmapOverlay}
                imageQuality={caseDetail.imageQuality}
                viewType={caseDetail.viewType}
                exposure={caseDetail.exposure}
                resolution={caseDetail.resolution}
              />

              {caseScanId && pathologyOptions.length > 0 && (
                <Card>
                  <CardHeader className="pb-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <CardTitle className="text-base">
                        Grad-CAM Pathology Heatmap
                      </CardTitle>
                      <Badge variant="info">AI Explanation Only</Badge>
                    </div>
                    <CardDescription>
                      Select any of the 18 pathology labels to generate a
                      Grad-CAM attention map from the DenseNet-121 model.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="flex flex-col sm:flex-row sm:items-end gap-3">
                      <div className="flex-1">
                        <Select
                          label="Pathology Label"
                          options={pathologyOptions}
                          value={effectivePathology}
                          onChange={(e) => {
                            setSelectedPathology(e.target.value);
                            gradCamMutation.reset();
                          }}
                          disabled={gradCamMutation.isPending}
                        />
                      </div>
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={
                          !caseScanId ||
                          !effectivePathology ||
                          gradCamMutation.isPending
                        }
                        isLoading={gradCamMutation.isPending}
                        loadingText="Generating..."
                        onClick={onGenerateGradCam}
                      >
                        Generate Grad-CAM
                      </Button>
                    </div>

                    {activeGradCam ? (
                      <p className="font-sans text-xs text-charcoal/85">
                        Active heatmap:{" "}
                        <span className="font-semibold">
                          {activeGradCam.pathology}
                        </span>
                        {activeGradCam.score !== null &&
                          ` (${(activeGradCam.score * 100).toFixed(1)}%)`}
                        {activeGradCam.targetLayer
                          ? ` · Layer: ${activeGradCam.targetLayer}`
                          : ""}
                        . Use the{" "}
                        <span className="font-semibold">AI Overlay</span> toggle
                        on the viewer to show or hide it over the original
                        X-ray.
                      </p>
                    ) : (
                      effectivePathology &&
                      effectivePathology !== defaultPathology && (
                        <p className="font-sans text-xs text-charcoal/70">
                          Click{" "}
                          <span className="font-semibold">
                            Generate Grad-CAM
                          </span>{" "}
                          to compute the attention heatmap for{" "}
                          <span className="font-semibold">
                            {effectivePathology}
                          </span>
                          .
                        </p>
                      )
                    )}

                    {gradCamMutation.isError && (
                      <Alert variant="alert" title="Grad-CAM Unavailable">
                        {gradCamMutation.error.message}
                      </Alert>
                    )}

                    <p className="font-sans text-[11px] text-charcoal/70 leading-relaxed">
                      AI explanation heatmap only — highlights regions that
                      influenced the model score. Not a clinical diagnosis or
                      proof of disease location.
                    </p>
                  </CardContent>
                </Card>
              )}

              <Card>
                <CardHeader>
                  <div className="flex items-center justify-between gap-2">
                    <CardTitle>AI-Generated Preliminary Findings</CardTitle>
                    <Badge variant="alert">AI Suggestion Only</Badge>
                  </div>
                  <CardDescription>
                    Displayed separately from your verified clinical assessment.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <Alert variant="alert" title="Clinical Disclaimer">
                    AI findings are preliminary suggestions and do not
                    constitute a confirmed diagnosis.
                  </Alert>

                  {caseDetail.aiFindings.length > 0 ? (
                    <ol className="list-decimal pl-5 space-y-2 text-sm font-sans text-charcoal">
                      {caseDetail.aiFindings.map((f) => (
                        <li key={f.id}>
                          <span className="font-semibold">{f.label}: </span>
                          {f.description}
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <p className="font-sans text-sm text-charcoal/75">
                      No AI preliminary findings attached to this case.
                    </p>
                  )}
                </CardContent>
              </Card>
            </div>

            {/* Right: Doctor Report Preparation & Approval Workflow */}
            <div className="xl:col-span-5 space-y-6">
              <Card>
                <CardHeader>
                  <CardTitle>Doctor Report Preparation &amp; Sign-Off</CardTitle>
                  <CardDescription>
                    Enter your verified clinical findings, save a draft, or
                    approve and digitally sign.
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <form noValidate className="space-y-4">
                    <Textarea
                      label="Clinical Findings"
                      rows={4}
                      required
                      disabled={actionMutation.isPending}
                      error={errors.findings?.message}
                      {...register("findings")}
                    />

                    <Textarea
                      label="Observations & Recommendations"
                      rows={3}
                      required
                      disabled={actionMutation.isPending}
                      error={errors.observations?.message}
                      {...register("observations")}
                    />

                    <Textarea
                      label="Additional Doctor Notes (Optional)"
                      rows={2}
                      disabled={actionMutation.isPending}
                      error={errors.doctorNotes?.message}
                      {...register("doctorNotes")}
                    />

                    <Input
                      label="Signature Reference (Optional)"
                      placeholder="Enter a signature reference, if required"
                      isMedicalData
                      disabled={actionMutation.isPending}
                      error={errors.signaturePinOrPassphrase?.message}
                      {...register("signaturePinOrPassphrase")}
                    />

                    {actionMutation.isError && (
                      <Alert variant="alert" title="Action Not Completed">
                        {actionMutation.error.message}
                      </Alert>
                    )}

                    {actionMutation.isSuccess && (
                      <Alert variant="info" title="Review Action Recorded">
                        {actionMutation.data.message}
                      </Alert>
                    )}

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-2 border-t border-navy-grey">
                      <Button
                        type="button"
                        variant="outline"
                        disabled={actionMutation.isPending}
                        onClick={() => handleSaveDraftOrRequestInfo("save_draft")}
                      >
                        Save Draft
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={actionMutation.isPending}
                        onClick={() =>
                          handleSaveDraftOrRequestInfo("request_info")
                        }
                      >
                        Request More Info
                      </Button>
                      <Button
                        type="button"
                        variant="danger"
                        disabled={actionMutation.isPending}
                        onClick={() => handleOpenConfirm("reject")}
                      >
                        Reject Case
                      </Button>
                      <Button
                        type="button"
                        variant="primary"
                        isLoading={actionMutation.isPending}
                        onClick={() => handleOpenConfirm("approve_and_sign")}
                      >
                        Approve &amp; Sign
                      </Button>
                    </div>
                  </form>
                </CardContent>
              </Card>
            </div>
          </div>
        </div>
      )}

      <Modal
        isOpen={Boolean(confirmAction)}
        onClose={() => setConfirmAction(null)}
        title={
          confirmAction === "approve_and_sign"
            ? "Confirm Report Approval & Signature"
            : "Confirm Case Rejection"
        }
        description="This action updates the patient's report status once confirmed by the backend."
        footer={
          <>
            <Button variant="outline" onClick={() => setConfirmAction(null)}>
              Cancel
            </Button>
            <Button
              variant={
                confirmAction === "approve_and_sign" ? "primary" : "danger"
              }
              onClick={executeConfirmedAction}
            >
              {confirmAction === "approve_and_sign"
                ? "Confirm Approve & Sign"
                : "Confirm Reject"}
            </Button>
          </>
        }
      >
        <p className="text-sm text-charcoal/85">
          {confirmAction === "approve_and_sign"
            ? "The verified report will only be marked as doctor-signed after the backend confirms the operation."
            : "Are you sure you want to reject this case?"}
        </p>
      </Modal>
    </div>
  );
}

export default function DoctorCaseDetailPage() {
  return (
    <Suspense
      fallback={
        <Card>
          <CardContent className="py-12 flex items-center justify-center gap-2 text-medical-blue">
            <Spinner size="md" label="Loading case" />
            <span className="font-sans text-sm text-charcoal">
              Loading case...
            </span>
          </CardContent>
        </Card>
      }
    >
      <DoctorCaseDetailContent />
    </Suspense>
  );
}
