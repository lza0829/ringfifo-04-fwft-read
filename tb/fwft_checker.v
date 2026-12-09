// 环队 FWFT 契约监视器：与 DUT 同拍采样，维护三档深度各自的参考队列，
// 独立核对：写后当拍队头可见、出队顺序、空读抑制、水位/满/空自洽。
// 只做观测与计数，不驱动 DUT；失败打印 `CHK FAIL`，并累计 chk_fail/chk_checks。
// 每拍输出一条 VT 键值行，供后端 app.contract 用 Python 参考模型独立复算。
// 对齐口径：激励在时钟沿活动区锁存（与 DUT 采样同一刻），输出在沿后 #1 采样，
// 避免测试台在 #1 窗口推进下一拍激励造成的采样竞争。
`timescale 1ns/1ps

module fwft_checker #(
    parameter WIDTH = 8
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire [1:0]       sel,
    input  wire             wr_en,
    input  wire [WIDTH-1:0] wr_data,
    input  wire             rd_en,
    input  wire [WIDTH-1:0] rd_data,
    input  wire             full,
    input  wire             empty,
    input  wire [5:0]       level
);
    // 三档参考队列平铺：R08 基址0/深8，R16 基址8/深16，R32 基址24/深32
    reg [WIDTH-1:0] qmem [0:63];
    reg [5:0]       qh [0:2];   // 队头（档内下标）
    reg [5:0]       qt [0:2];   // 队尾（档内下标）
    reg [5:0]       qc [0:2];   // 计数

    integer seq;
    integer chk_fail;
    integer chk_checks;

    // 时钟沿活动区锁存“本拍被 DUT 采样的激励”与“本拍周期内读口呈现值”
    reg             cap_wr;
    reg             cap_rd_en;
    reg             cap_rst;
    reg [1:0]       cap_sel;
    reg [WIDTH-1:0] cap_wd;
    reg [WIDTH-1:0] cap_rd;
    always @(posedge clk) begin
        cap_wr    <= wr_en;
        cap_rd_en <= rd_en;
        cap_rst   <= rst_n;
        cap_sel   <= sel;
        cap_wd    <= wr_data;
        cap_rd    <= rd_data;
    end

    // 与 DUT 一致的异步复位：rst_n 拉低即刻清空三档参考队列，
    // 不依赖沿后 #1 窗口里 rst_n 的采样顺序（测试台可能在该窗口释放复位）。
    always @(negedge rst_n) begin
        qh[0] = 0; qt[0] = 0; qc[0] = 0;
        qh[1] = 0; qt[1] = 0; qc[1] = 0;
        qh[2] = 0; qt[2] = 0; qc[2] = 0;
    end

    function integer base_of;
        input [1:0] s;
        begin
            case (s)
                2'd0: base_of = 0;
                2'd1: base_of = 8;
                default: base_of = 24;
            endcase
        end
    endfunction

    function integer depth_of;
        input [1:0] s;
        begin
            case (s)
                2'd0: depth_of = 8;
                2'd1: depth_of = 16;
                default: depth_of = 32;
            endcase
        end
    endfunction

    initial begin
        seq = 0;
        chk_fail = 0;
        chk_checks = 0;
        qh[0] = 0; qt[0] = 0; qc[0] = 0;
        qh[1] = 0; qt[1] = 0; qc[1] = 0;
        qh[2] = 0; qt[2] = 0; qc[2] = 0;
    end

    always @(posedge clk) begin
        #1;
        seq = seq + 1;
        if (!cap_rst) begin
            qh[0] = 0; qt[0] = 0; qc[0] = 0;
            qh[1] = 0; qt[1] = 0; qc[1] = 0;
            qh[2] = 0; qt[2] = 0; qc[2] = 0;
            $display("VT seq=%0d sel=%0d rst=0 wr=%0d wd=%02h rd=%0d cap=%02h rdv=%02h full=%0d empty=%0d lvl=%0d qc=0 head=00",
                seq, cap_sel, cap_wr, cap_wd, cap_rd_en, cap_rd, rd_data, full, empty, level);
        end else begin
            integer s, D, base;
            integer rd_acc, wr_acc;
            reg [WIDTH-1:0] exp_head;
            s = cap_sel;
            D = depth_of(s);
            base = base_of(s);

            // 与 RTL 同一裁决口径：空读抑制；满写仅在同拍有效读出时让位
            rd_acc = (cap_rd_en && qc[s] > 0) ? 1 : 0;
            wr_acc = (cap_wr && (qc[s] < D || rd_acc)) ? 1 : 0;

            // 1) 出队数据序：出队沿周期内读到的 cap_rd 必须是参考队头
            if (rd_acc) begin
                chk_checks = chk_checks + 1;
                exp_head = qmem[base + qh[s]];
                if (cap_rd !== exp_head) begin
                    chk_fail = chk_fail + 1;
                    $display("CHK FAIL reason=order seq=%0d sel=%0d exp=%02h got=%02h",
                        seq, s, exp_head, cap_rd);
                end
            end

            // 推进参考模型
            if (wr_acc) begin
                qmem[base + qt[s]] = cap_wd;
                qt[s] = (qt[s] + 1 >= D) ? 6'd0 : qt[s] + 6'd1;
                qc[s] = qc[s] + 6'd1;
            end
            if (rd_acc) begin
                qh[s] = (qh[s] + 1 >= D) ? 6'd0 : qh[s] + 6'd1;
                qc[s] = qc[s] - 6'd1;
            end

            // 2) 水位 / 满 / 空 与参考模型同拍自洽（输出为沿后 #1 稳定值）
            chk_checks = chk_checks + 1;
            if (level !== qc[s]) begin
                chk_fail = chk_fail + 1;
                $display("CHK FAIL reason=level seq=%0d sel=%0d exp=%0d got=%0d",
                    seq, s, qc[s], level);
            end
            chk_checks = chk_checks + 1;
            if (empty !== (qc[s] == 0)) begin
                chk_fail = chk_fail + 1;
                $display("CHK FAIL reason=empty seq=%0d sel=%0d exp=%0d got=%0d",
                    seq, s, (qc[s] == 0), empty);
            end
            chk_checks = chk_checks + 1;
            if (full !== (qc[s] == D)) begin
                chk_fail = chk_fail + 1;
                $display("CHK FAIL reason=full seq=%0d sel=%0d exp=%0d got=%0d",
                    seq, s, (qc[s] == D), full);
            end

            // 3) FWFT 可见性：非空当拍 rd_data 必须是队头；空态必须确定吐 0
            chk_checks = chk_checks + 1;
            if (empty === 1'b0) begin
                exp_head = qmem[base + qh[s]];
                if (rd_data !== exp_head) begin
                    chk_fail = chk_fail + 1;
                    $display("CHK FAIL reason=visible seq=%0d sel=%0d exp=%02h got=%02h qc=%0d",
                        seq, s, exp_head, rd_data, qc[s]);
                end
            end else if (rd_data !== {WIDTH{1'b0}}) begin
                chk_fail = chk_fail + 1;
                $display("CHK FAIL reason=empty-rdv seq=%0d sel=%0d exp=00 got=%02h",
                    seq, s, rd_data);
            end

            $display("VT seq=%0d sel=%0d rst=1 wr=%0d wd=%02h rd=%0d cap=%02h rdv=%02h full=%0d empty=%0d lvl=%0d qc=%0d head=%02h",
                seq, s, cap_wr, cap_wd, cap_rd_en, cap_rd, rd_data, full, empty, level,
                qc[s], (qc[s] > 0 ? qmem[base + qh[s]] : {WIDTH{1'b0}}));
        end
    end
endmodule
