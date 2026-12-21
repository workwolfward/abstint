// 被调函数内部的检查点：ten_over 的除数 v 在调用处等于 x - 1，x = 1 时除零。
int ten_over(int v) {
  return 10 / v;   //@ expect: bug
}

int main(int x) {
  return ten_over(x - 1);
}
