// 循环不变量 i + k == 16 使 a[i] 恒安全；循环头要访问 9 次，
// 初始展开界 8 不够（UNKNOWN），迭代加深到 16 后 REFUTED。
int main() {
  int a[16];
  int i;
  int k;
  i = 0;
  k = 16;
  while (i < k) {
    a[i] = 0;       //@ expect: safe
    i = i + 1;
    k = k - 1;
  }
  return 0;
}
