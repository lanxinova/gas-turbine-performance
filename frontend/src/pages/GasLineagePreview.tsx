import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Statistic,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  CheckCircleOutlined,
  ExperimentOutlined,
  SafetyCertificateOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { useEffect, useState } from 'react';
import api from '../api/client';
import type { GasTurbine } from '../api/types';

const { Text } = Typography;

interface GasLineagePreviewResponse {
  scope: string;
  digest_verified: boolean;
  content_sha256: string;
  lineage_source: {
    source_system: string;
    source_instance: string;
    station_code: string;
    gas_source_code: string | null;
    gc_analyzer_code: string;
    metering_reading_id: number;
    gc_reading_id: number;
    metering_ts_utc: string;
    gc_ts_utc: string;
    operator_timezone: string;
    time_evidence: string;
  };
  basis_alignment: {
    upstream_reference_temp_c: number;
    normalized_reference_temp_c: number;
    basis_conversion_factor: number;
    normalized_flow_nm3h: number;
    normalized_lhv_kj_nm3: number;
    fuel_thermal_input_mw: number;
    wobbe_kj_nm3: number;
    wobbe_deviation_pct: number;
  };
  gas_turbine: {
    code: string;
    name: string;
    rated_power_mw: number;
    rated_heat_rate_kj_kwh: number;
    rated_efficiency: number;
  };
  iso_2314_preview: {
    measured_power_mw: number;
    corrected_power_mw: number;
    measured_heat_rate_kj_kwh: number;
    corrected_heat_rate_kj_kwh: number;
    measured_efficiency: number;
    corrected_efficiency: number;
    power_deviation_vs_rated_pct: number;
    heat_rate_deviation_vs_rated_pct: number;
    temp_correction: number;
    pressure_correction: number;
    humidity_correction: number;
  };
  combined_cycle_preview: {
    cc_unit_code: string | null;
    rated_cc_efficiency: number | null;
    measured_st_power_mw: number;
    cc_total_power_mw: number | null;
    cc_efficiency: number | null;
  };
  warnings: string[];
  boundary_notice: string;
}

const VALID_DEMO_ENVELOPE = {
  schema_version: 'gas-metering-lineage/v1',
  source_system: 'gas-fuel-metering',
  source_instance: 'gas-fuel-metering-demo',
  station_code: 'MS-01',
  station_name: '一号燃机进气计量站',
  gas_source_code: 'SRC-001',
  gc_analyzer_code: 'GC-01',
  metering_reading_id: 1001,
  gc_reading_id: 2001,
  metering_ts_utc: '2026-12-01T08:00:00Z',
  gc_ts_utc: '2026-12-01T08:04:00Z',
  time_gap_seconds: 240.0,
  operator_timezone: 'Asia/Shanghai',
  time_evidence: '中控室按北京时间核对标况计量与色谱热值',
  reference_condition: {
    reference_temp_c: 20.0,
    reference_pressure_kpa: 101.325,
    combustion_ref_temp_c: 25.0,
    humidity_basis: 'dry',
    standard_code: 'GB/T 11062-2014 & GB/T 22634',
  },
  metering: {
    actual_volume_rate_m3h: 2150.0,
    normal_volume_rate_nm3h: 67982.904,
    absolute_pressure_kpa: 3101.32,
    temperature_c: 20.0,
    source: 'PRIMARY',
    validity: 'VALID',
  },
  gas_quality: {
    lhv_mj_nm3: 34.706,
    lhv_kj_nm3: 34706.0,
    hhv_mj_nm3: 38.524,
    hhv_kj_nm3: 38524.0,
    wobbe_mj_nm3: 49.682,
    wobbe_kj_nm3: 49682.0,
    density_kg_nm3: 0.7241,
    ch4_pct: 94.5,
    validity: 'VALID',
  },
  thermal_input_mw: 655.3924,
  calibration_snapshots: {
    metering_station: { verified_until_utc: '2027-06-01T00:00:00Z', status: 'VALID' },
    gc_analyzer: { verified_until_utc: '2027-05-01T00:00:00Z', status: 'VALID' },
  },
  boundary_notice: {
    is_simulated_or_offline_export: true,
    not_dcs_custody_settlement: true,
    note: '仅作跨系统能效情景核验血缘依据，不作为贸易交接或在线 DCS 闭环控制信号。',
  },
  content_sha256: 'c9100c7b343d9622aa35c34a763f40c8030f8fa01375dc8ef59345b7f4f8764d',
};

export default function GasLineagePreview() {
  const [turbines, setTurbines] = useState<GasTurbine[]>([]);
  const [gtCode, setGtCode] = useState<string>('GT-01');
  const [gtPowerMw, setGtPowerMw] = useState<number>(268.0);
  const [stPowerMw, setStPowerMw] = useState<number>(122.0);
  const [ambientTempC, setAmbientTempC] = useState<number>(24.0);
  const [ambientPressKpa, setAmbientPressKpa] = useState<number>(100.9);
  const [relHumidity, setRelHumidity] = useState<number>(0.62);
  const [nominalWobbe, setNominalWobbe] = useState<number>(48000.0);
  const [lineageJson, setLineageJson] = useState<string>(JSON.stringify(VALID_DEMO_ENVELOPE, null, 2));
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<GasLineagePreviewResponse | null>(null);

  useEffect(() => {
    api.get<GasTurbine[]>('/gas-turbines')
      .then((res) => {
        setTurbines(res.data);
        if (res.data.length > 0) setGtCode(res.data[0].code);
      })
      .catch(() => undefined);
  }, []);

  const loadValidDemo = () => {
    setLineageJson(JSON.stringify(VALID_DEMO_ENVELOPE, null, 2));
    setErrorMsg(null);
    setResult(null);
  };

  const loadTamperedDemo = () => {
    const tampered = {
      ...VALID_DEMO_ENVELOPE,
      gas_quality: { ...VALID_DEMO_ENVELOPE.gas_quality, lhv_kj_nm3: 36500.0 },
    };
    setLineageJson(JSON.stringify(tampered, null, 2));
    setErrorMsg(null);
    setResult(null);
  };

  const runPreview = async () => {
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(lineageJson);
    } catch {
      setErrorMsg('血缘 JSON 格式错误，请检查大括号与引号。');
      return;
    }
    setLoading(true);
    setErrorMsg(null);
    try {
      const resp = await api.post<GasLineagePreviewResponse>('/integration/fuel-lineage/preview', {
        gas_turbine_code: gtCode,
        measured_gt_power_mw: gtPowerMw,
        measured_st_power_mw: stPowerMw,
        ambient_temp_c: ambientTempC,
        ambient_pressure_kpa: ambientPressKpa,
        relative_humidity: relHumidity,
        nominal_wobbe_kj_nm3: nominalWobbe,
        lineage: parsed,
      });
      setResult(resp.data);
      message.success('SHA-256 血缘验签与 ISO 2314 / 联合循环情景试算完成');
    } catch (err: any) {
      const detail = err?.response?.data?.detail || '血缘核验或情景试算被拒绝';
      setErrorMsg(String(detail));
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        message="燃气计量热值血缘（gas-metering-lineage/v1）只读验签与 ISO 2314 / 联合循环情景试算"
        description="粘贴来自燃气计量系统（gas-fuel-metering）导出的 JSON 血缘载荷，后端重算校验 SHA-256 摘要、双单位一致性与 20℃/101.325 kPa 参比标况后执行零落库试算；不接入现场 DCS 或贸易结算。"
      />

      <Card
        title={(
          <Space>
            <SafetyCertificateOutlined />
            <span>跨仓血缘载荷与燃机工况输入</span>
          </Space>
        )}
        extra={(
          <Space wrap>
            <Button icon={<ExperimentOutlined />} onClick={loadValidDemo}>载入合法带签血缘</Button>
            <Button danger onClick={loadTamperedDemo}>载入摘要篡改演练</Button>
            <Button type="primary" loading={loading} onClick={runPreview}>执行验签与情景试算</Button>
          </Space>
        )}
      >
        <Row gutter={[12, 12]} style={{ marginBottom: 14 }}>
          <Col xs={12} md={4}>
            <Text type="secondary">目标燃机</Text>
            <Select
              style={{ width: '100%', marginTop: 4 }}
              value={gtCode}
              onChange={setGtCode}
              options={
                turbines.length > 0
                  ? turbines.map((t) => ({ value: t.code, label: `${t.code} ${t.name}` }))
                  : [{ value: 'GT-01', label: 'GT-01 默认燃机' }]
              }
            />
          </Col>
          <Col xs={12} md={4}>
            <Text type="secondary">燃机实测出力 (MW)</Text>
            <InputNumber style={{ width: '100%', marginTop: 4 }} min={1} max={1000} value={gtPowerMw} onChange={(v) => setGtPowerMw(v ?? 268)} />
          </Col>
          <Col xs={12} md={4}>
            <Text type="secondary">汽机实测出力 (MW)</Text>
            <InputNumber style={{ width: '100%', marginTop: 4 }} min={0} max={600} value={stPowerMw} onChange={(v) => setStPowerMw(v ?? 0)} />
          </Col>
          <Col xs={12} md={4}>
            <Text type="secondary">环境温度 (℃)</Text>
            <InputNumber style={{ width: '100%', marginTop: 4 }} min={-40} max={60} value={ambientTempC} onChange={(v) => setAmbientTempC(v ?? 15)} />
          </Col>
          <Col xs={12} md={4}>
            <Text type="secondary">大气压 (kPa)</Text>
            <InputNumber style={{ width: '100%', marginTop: 4 }} min={70} max={115} step={0.1} value={ambientPressKpa} onChange={(v) => setAmbientPressKpa(v ?? 101.325)} />
          </Col>
          <Col xs={12} md={4}>
            <Text type="secondary">相对湿度 (0-1)</Text>
            <InputNumber style={{ width: '100%', marginTop: 4 }} min={0} max={1} step={0.05} value={relHumidity} onChange={(v) => setRelHumidity(v ?? 0.6)} />
          </Col>
          <Col xs={24} md={8}>
            <Text type="secondary">标称沃泊指数基准 (kJ/Nm³，±5% 稳燃警戒)</Text>
            <InputNumber style={{ width: '100%', marginTop: 4 }} min={35000} max={60000} step={200} value={nominalWobbe} onChange={(v) => setNominalWobbe(v ?? 48000)} />
          </Col>
        </Row>

        <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>
          gas-metering-lineage/v1 血缘 JSON（可从 gas-fuel-metering“血缘导出”页一键复制粘贴）
        </Text>
        <Input.TextArea
          rows={10}
          style={{ fontFamily: 'monospace', fontSize: 12 }}
          value={lineageJson}
          onChange={(e) => setLineageJson(e.target.value)}
        />

        {errorMsg && (
          <Alert
            type="error"
            showIcon
            style={{ marginTop: 12 }}
            message="血缘核验未通过（已拦截）"
            description={errorMsg}
          />
        )}
      </Card>

      {result && (
        <Card
          title={(
            <Space>
              <CheckCircleOutlined style={{ color: '#52c41a' }} />
              <span>只读情景试算结果（零落库）</span>
              <Tag color="green">SHA-256 验签通过</Tag>
            </Space>
          )}
        >
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            {result.warnings.length > 0 && (
              <Alert
                type="warning"
                showIcon
                icon={<WarningOutlined />}
                message={`检测到 ${result.warnings.length} 项运行或检定口径提醒`}
                description={(
                  <ul style={{ margin: '4px 0 0 18px', padding: 0 }}>
                    {result.warnings.map((w) => <li key={w}>{w}</li>)}
                  </ul>
                )}
              />
            )}

            <Row gutter={[12, 12]}>
              <Col xs={12} md={4}>
                <Statistic title="ISO 修正出力" value={result.iso_2314_preview.corrected_power_mw} suffix="MW" precision={2} />
              </Col>
              <Col xs={12} md={4}>
                <Statistic
                  title="ISO 简单循环效率"
                  value={result.iso_2314_preview.corrected_efficiency * 100}
                  suffix="%"
                  precision={2}
                  valueStyle={{ color: '#0e7490' }}
                />
              </Col>
              <Col xs={12} md={4}>
                <Statistic title="ISO 修正热耗率" value={result.iso_2314_preview.corrected_heat_rate_kj_kwh} suffix="kJ/kWh" precision={1} />
              </Col>
              <Col xs={12} md={4}>
                <Statistic
                  title="联合循环总出力"
                  value={result.combined_cycle_preview.cc_total_power_mw ?? 0}
                  suffix="MW"
                  precision={2}
                />
              </Col>
              <Col xs={12} md={4}>
                <Statistic
                  title="联合循环热效率"
                  value={(result.combined_cycle_preview.cc_efficiency ?? 0) * 100}
                  suffix="%"
                  precision={2}
                  valueStyle={{ color: '#389e0d' }}
                />
              </Col>
              <Col xs={12} md={4}>
                <Statistic
                  title="沃泊指数偏差"
                  value={result.basis_alignment.wobbe_deviation_pct}
                  suffix="%"
                  precision={2}
                  valueStyle={{ color: Math.abs(result.basis_alignment.wobbe_deviation_pct) > 5 ? '#cf1322' : undefined }}
                />
              </Col>
            </Row>

            <Descriptions size="small" bordered column={{ xs: 1, md: 3 }} title="上游血缘与标况折算明细">
              <Descriptions.Item label="来源系统 / 实例">{result.lineage_source.source_system} / {result.lineage_source.source_instance}</Descriptions.Item>
              <Descriptions.Item label="计量站 / 气源 / GC">{result.lineage_source.station_code} / {result.lineage_source.gas_source_code || '-'} / {result.lineage_source.gc_analyzer_code}</Descriptions.Item>
              <Descriptions.Item label="读数 ID（计量 / GC）">#{result.lineage_source.metering_reading_id} / #{result.lineage_source.gc_reading_id}</Descriptions.Item>
              <Descriptions.Item label="折算后标况流量 (20℃)">{result.basis_alignment.normalized_flow_nm3h} Nm³/h</Descriptions.Item>
              <Descriptions.Item label="折算后低位热值 (20℃)">{result.basis_alignment.normalized_lhv_kj_nm3} kJ/Nm³</Descriptions.Item>
              <Descriptions.Item label="燃料输入热功率">{result.basis_alignment.fuel_thermal_input_mw} MWth</Descriptions.Item>
              <Descriptions.Item label="操作者时区与时间依据" span={2}>{result.lineage_source.operator_timezone} | {result.lineage_source.time_evidence}</Descriptions.Item>
              <Descriptions.Item label="内容 SHA-256"><Text code>{result.content_sha256.slice(0, 16)}...</Text></Descriptions.Item>
              <Descriptions.Item label="边界声明" span={3}>{result.boundary_notice}</Descriptions.Item>
            </Descriptions>
          </Space>
        </Card>
      )}
    </Space>
  );
}
